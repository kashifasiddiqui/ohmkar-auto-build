"""Smart Excel Temperature & Humidity Data Generator (Strict Range Mode) — Streamlit UI."""

from __future__ import annotations

import io
import json
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import streamlit as st

# Ensure project root is importable regardless of launch directory
APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from config.settings import (
    DEFAULT_INTERVAL_UNITS,
    OPERATION_MODES,
    SEASON_OPTIONS,
    SMOOTHNESS_PRESETS,
    GenerationProfile,
    SensorConfig,
    default_sensor_config,
)
from engine.pipeline import PipelineResult, run_workbook_generation
from engine.validation import summarize_validation_reports
from excel.column_mapper import auto_detect_mapping
from excel.excel_reader import (
    create_template_workbook_bytes,
    detect_header_row,
    inspect_worksheet,
    load_workbook_from_source,
    read_sheet_preview,
)
from visualization.charts import (
    build_correlation_scatter,
    build_sensor_timeseries_chart,
    build_step_change_histogram,
)

PROFILES_DIR = APP_ROOT / "saved_profiles"


def _init_session_state() -> None:
    defaults = {
        "workbook_bytes": None,
        "workbook_name": None,
        "is_xlsm": False,
        "sensor_configs": {},
        "pipeline_result": None,
        "loaded_profile": None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _list_saved_profiles() -> List[Path]:
    if not PROFILES_DIR.exists():
        return []
    return sorted(PROFILES_DIR.glob("*.json"))


def _render_sidebar_profiles() -> None:
    st.sidebar.header("Generation Profiles")
    saved_files = _list_saved_profiles()
    if saved_files:
        selected = st.sidebar.selectbox(
            "Load saved profile",
            options=[p.stem for p in saved_files],
            index=0,
        )
        if st.sidebar.button("Apply Profile", use_container_width=True):
            profile_path = PROFILES_DIR / f"{selected}.json"
            profile = GenerationProfile.from_json(profile_path.read_text(encoding="utf-8"))
            st.session_state["loaded_profile"] = profile
            st.session_state["sensor_configs"] = {s.column_name: s for s in profile.sensors}
            st.sidebar.success(f"Loaded profile '{profile.name}'.")
    else:
        st.sidebar.caption("No saved profiles yet. Configure sensors and save below.")

    uploaded_profile = st.sidebar.file_uploader("Import profile (.json)", type=["json"], key="import_profile")
    if uploaded_profile is not None:
        try:
            profile = GenerationProfile.from_json(uploaded_profile.getvalue().decode("utf-8"))
            st.session_state["loaded_profile"] = profile
            st.session_state["sensor_configs"] = {s.column_name: s for s in profile.sensors}
            st.sidebar.success(f"Imported '{profile.name}'.")
        except Exception as exc:
            st.sidebar.error(f"Invalid profile JSON: {exc}")

    st.sidebar.divider()
    st.sidebar.info(
        "**Synthetic Data Notice**\n\n"
        "Generated values are synthetic readings bounded to your configured limits "
        "for simulation, testing, or analysis — not verified physical measurements."
    )


def main() -> None:
    st.set_page_config(
        page_title="Smart Excel Temp & Humidity Generator",
        page_icon="🌡️",
        layout="wide",
    )
    _init_session_state()
    _render_sidebar_profiles()

    st.title("Smart Excel Temperature & Humidity Data Generator")
    st.caption(
        "Option A: Strict Range Mode — Bounded mean-reverting stochastic generation with "
        "workbook structure preservation."
    )

    tab_single, tab_batch = st.tabs(["Single Workbook Generator", "Batch Processing"])

    with tab_single:
        _render_single_workbook_workflow()

    with tab_batch:
        _render_batch_workflow()


def _render_single_workbook_workflow() -> None:
    # ------------------------------------------------------------------
    # Step 1 — Workbook
    # ------------------------------------------------------------------
    st.header("Step 1 — Workbook")
    col_up, col_tpl = st.columns([3, 1])

    with col_up:
        uploaded = st.file_uploader(
            "Upload your Excel workbook (.xlsx or .xlsm)",
            type=["xlsx", "xlsm"],
            key="single_workbook_uploader",
        )
    with col_tpl:
        st.write("")
        st.write("")
        if st.button("Load Sample Multi-Sensor Workbook", use_container_width=True):
            st.session_state["workbook_bytes"] = create_template_workbook_bytes()
            st.session_state["workbook_name"] = "sample_multi_sensor.xlsx"
            st.session_state["is_xlsm"] = False
            st.session_state["pipeline_result"] = None

    if uploaded is not None:
        raw_bytes = uploaded.getvalue()
        if raw_bytes != st.session_state.get("workbook_bytes"):
            st.session_state["workbook_bytes"] = raw_bytes
            st.session_state["workbook_name"] = uploaded.name
            st.session_state["is_xlsm"] = uploaded.name.lower().endswith(".xlsm")
            st.session_state["pipeline_result"] = None

    wb_bytes = st.session_state.get("workbook_bytes")
    if not wb_bytes:
        st.info("Upload an Excel workbook or click **Load Sample Multi-Sensor Workbook** to begin.")
        return

    is_xlsm = bool(st.session_state.get("is_xlsm", False))
    wb = load_workbook_from_source(wb_bytes, keep_vba=is_xlsm, data_only=False)

    col_sheet, col_hdr = st.columns([2, 1])
    with col_sheet:
        sheet_name = st.selectbox("Target worksheet", options=wb.sheetnames, index=0)
    ws = wb[sheet_name]
    detected_hdr = detect_header_row(ws)
    with col_hdr:
        header_row = int(
            st.number_input(
                "Header row (1-based)",
                min_value=1,
                max_value=max(1, ws.max_row or 1),
                value=detected_hdr,
                step=1,
            )
        )

    inspection = inspect_worksheet(wb, sheet_name=sheet_name, header_row=header_row)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Workbook", st.session_state["workbook_name"])
    m2.metric("Detected Columns", len(inspection.columns))
    m3.metric("Existing Data Rows", inspection.data_row_count)
    m4.metric("Sheets in Workbook", len(wb.sheetnames))

    with st.expander("Preview Original Worksheet Data", expanded=False):
        preview_df = read_sheet_preview(wb, sheet_name, inspection, max_rows=50)
        st.dataframe(preview_df, use_container_width=True)

    if not inspection.columns:
        st.warning("No columns detected on this worksheet at the selected header row.")
        return

    # ------------------------------------------------------------------
    # Step 2 — Column Mapping
    # ------------------------------------------------------------------
    st.header("Step 2 — Column Mapping")
    detected = auto_detect_mapping(inspection)
    all_col_names = [c.name for c in inspection.columns]

    ts_options = ["<None / Auto-Generate>"] + all_col_names
    default_ts_idx = (
        ts_options.index(detected.timestamp_column)
        if detected.timestamp_column in ts_options
        else 0
    )

    c_ts, c_temp, c_hum = st.columns(3)
    with c_ts:
        selected_ts = st.selectbox("Timestamp column", options=ts_options, index=default_ts_idx)
        timestamp_column = None if selected_ts == "<None / Auto-Generate>" else selected_ts
    with c_temp:
        selected_temp_cols = st.multiselect(
            "Temperature columns",
            options=[c for c in all_col_names if c != timestamp_column],
            default=[c for c in detected.temperature_columns if c != timestamp_column],
        )
    with c_hum:
        selected_hum_cols = st.multiselect(
            "Humidity columns",
            options=[c for c in all_col_names if c != timestamp_column and c not in selected_temp_cols],
            default=[
                c
                for c in detected.humidity_columns
                if c != timestamp_column and c not in selected_temp_cols
            ],
        )

    selected_sensors = [(col, "temperature") for col in selected_temp_cols] + [
        (col, "humidity") for col in selected_hum_cols
    ]

    if not selected_sensors:
        st.warning("Select at least one Temperature or Humidity column to configure generation.")
        return

    # ------------------------------------------------------------------
    # Step 3 — Sensor Configuration
    # ------------------------------------------------------------------
    st.header("Step 3 — Sensor Configuration (Strict Range Mode)")
    loaded_profile: Optional[GenerationProfile] = st.session_state.get("loaded_profile")
    existing_configs: Dict[str, SensorConfig] = st.session_state.get("sensor_configs", {})

    active_configs: List[SensorConfig] = []

    for col_name, sensor_type in selected_sensors:
        cfg = existing_configs.get(col_name)
        if cfg is None or cfg.sensor_type != sensor_type:
            cfg = default_sensor_config(col_name, sensor_type)
            if sensor_type == "humidity":
                cfg.paired_temp_column = detected.suggested_pairs.get(col_name)

        unit = "°C" if sensor_type == "temperature" else "%"
        with st.expander(
            f"{col_name} ({sensor_type.title()}) — Range [{cfg.lower_bound:.2f}, {cfg.upper_bound:.2f}] {unit}",
            expanded=True,
        ):
            r1, r2, r3, r4, r5 = st.columns(5)
            with r1:
                target = float(
                    st.number_input(
                        f"Target ({unit})",
                        value=float(cfg.target),
                        step=0.5,
                        key=f"{col_name}_target",
                    )
                )
            with r2:
                variation = float(
                    st.number_input(
                        f"Variation (± {unit})",
                        min_value=0.01,
                        value=float(cfg.variation),
                        step=0.5,
                        key=f"{col_name}_var",
                    )
                )
            with r3:
                decimals = int(
                    st.number_input(
                        "Decimal places",
                        min_value=0,
                        max_value=6,
                        value=int(cfg.decimals),
                        step=1,
                        key=f"{col_name}_dec",
                    )
                )
            with r4:
                use_max_change = st.checkbox(
                    "Limit max step Δ",
                    value=cfg.max_change is not None,
                    key=f"{col_name}_use_mc",
                )
                max_change = (
                    float(
                        st.number_input(
                            f"Max change / reading ({unit})",
                            min_value=0.01,
                            value=float(cfg.max_change or (0.4 if sensor_type == "temperature" else 1.2)),
                            step=0.1,
                            key=f"{col_name}_mc",
                        )
                    )
                    if use_max_change
                    else None
                )
            with r5:
                use_init = st.checkbox(
                    "Custom initial value",
                    value=cfg.initial_value is not None,
                    key=f"{col_name}_use_init",
                )
                init_key = f"{col_name}_init"
                lower_b = target - variation
                upper_b = target + variation
                if init_key in st.session_state:
                    st.session_state[init_key] = float(
                        min(max(st.session_state[init_key], lower_b), upper_b)
                    )
                initial_value = (
                    float(
                        st.number_input(
                            f"Initial reading ({unit})",
                            min_value=lower_b,
                            max_value=upper_b,
                            value=float(
                                min(max(cfg.initial_value if cfg.initial_value is not None else target, lower_b), upper_b)
                            ),
                            step=0.1,
                            key=init_key,
                        )
                    )
                    if use_init
                    else None
                )

            st.caption(
                f"Strict Permitted Range: **{target - variation:.{decimals}f}{unit} ≤ Xₜ ≤ {target + variation:.{decimals}f}{unit}**"
            )

            # Smoothness & advanced environmental controls per sensor
            s1, s2, s3, s4 = st.columns(4)
            with s1:
                smoothness = st.selectbox(
                    "Fluctuation mode",
                    options=["smooth", "natural", "dynamic"],
                    index=["smooth", "natural", "dynamic"].index(cfg.smoothness),
                    key=f"{col_name}_smooth",
                )
            preset = SMOOTHNESS_PRESETS[smoothness]
            default_noise_ratio = (
                cfg.noise_ratio
                if cfg.noise_ratio is not None and cfg.smoothness == smoothness
                else preset["noise_ratio"]
            )
            default_alpha = (
                cfg.alpha
                if cfg.alpha is not None and cfg.smoothness == smoothness
                else preset["alpha"]
            )
            with s2:
                noise_pct = float(
                    st.slider(
                        "Noise (% of range width)",
                        min_value=0.5,
                        max_value=20.0,
                        value=round(default_noise_ratio * 100.0, 2),
                        step=0.25,
                        key=f"{col_name}_{smoothness}_noise",
                    )
                )
            with s3:
                alpha = float(
                    st.slider(
                        "Mean reversion (α)",
                        min_value=0.01,
                        max_value=0.60,
                        value=float(default_alpha),
                        step=0.01,
                        key=f"{col_name}_{smoothness}_alpha",
                    )
                )
            with s4:
                season = st.selectbox(
                    "Season profile",
                    options=SEASON_OPTIONS,
                    index=SEASON_OPTIONS.index(cfg.season),
                    key=f"{col_name}_season",
                )

            adv1, adv2, adv3 = st.columns(3)
            with adv1:
                use_daily = st.checkbox(
                    "Apply daily diurnal cycle",
                    value=cfg.use_daily_pattern,
                    key=f"{col_name}_daily",
                )
            paired_temp: Optional[str] = None
            corr_mode = "independent"
            if sensor_type == "humidity" and selected_temp_cols:
                with adv2:
                    corr_mode = st.selectbox(
                        "Sensor relationship",
                        options=["independent", "mild", "strong"],
                        index=["independent", "mild", "strong"].index(cfg.correlation_mode),
                        format_func=lambda x: {
                            "independent": "Independent generation (Default)",
                            "mild": "Mild environmental correlation",
                            "strong": "Strong environmental correlation",
                        }[x],
                        key=f"{col_name}_corr",
                    )
                with adv3:
                    if corr_mode != "independent":
                        default_pair_idx = (
                            selected_temp_cols.index(cfg.paired_temp_column)
                            if cfg.paired_temp_column in selected_temp_cols
                            else 0
                        )
                        paired_temp = st.selectbox(
                            "Correlated temperature sensor",
                            options=selected_temp_cols,
                            index=default_pair_idx,
                            key=f"{col_name}_pair",
                        )

            updated_cfg = SensorConfig(
                column_name=col_name,
                sensor_type=sensor_type,
                target=target,
                variation=variation,
                decimals=decimals,
                smoothness=smoothness,
                alpha=alpha,
                noise_ratio=noise_pct / 100.0,
                max_change=max_change,
                initial_value=initial_value,
                paired_temp_column=paired_temp,
                correlation_mode=corr_mode,
                season=season,
                use_daily_pattern=use_daily,
            )
            existing_configs[col_name] = updated_cfg
            active_configs.append(updated_cfg)

    st.session_state["sensor_configs"] = existing_configs

    # ------------------------------------------------------------------
    # Step 4 — Generation Settings
    # ------------------------------------------------------------------
    st.header("Step 4 — Generation")
    default_op = loaded_profile.operation_mode if loaded_profile else "fill_empty"
    default_rows = (
        loaded_profile.row_count
        if loaded_profile
        else (inspection.data_row_count if inspection.data_row_count > 0 else 1000)
    )
    default_seed = loaded_profile.seed if loaded_profile else 42

    g1, g2, g3, g4 = st.columns(4)
    with g1:
        operation_mode = st.selectbox(
            "Excel operation",
            options=OPERATION_MODES,
            index=OPERATION_MODES.index(default_op),
            format_func=lambda m: {
                "fill_empty": "Fill empty cells",
                "replace": "Replace existing values",
                "append": "Append new records",
            }[m],
        )
    with g2:
        if operation_mode == "fill_empty" and inspection.data_row_count > 0:
            row_count = inspection.data_row_count
            st.number_input(
                "Target rows (from sheet)",
                value=row_count,
                disabled=True,
                help="Fill empty cells operates across existing rows in the worksheet.",
            )
        else:
            row_count = int(
                st.number_input(
                    "Number of rows",
                    min_value=1,
                    max_value=100000,
                    value=max(1, int(default_rows)),
                    step=50,
                )
            )
    with g3:
        use_seed = st.checkbox("Use reproducible random seed", value=default_seed is not None)
        seed = (
            int(st.number_input("Random seed", min_value=0, value=int(default_seed or 42), step=1))
            if use_seed
            else None
        )
    with g4:
        ts_mode = st.selectbox(
            "Timestamp handling",
            options=["existing", "fill_missing", "generate"],
            format_func=lambda m: {
                "existing": "Preserve existing timestamps",
                "fill_missing": "Fill missing timestamps",
                "generate": "Auto-generate timestamps",
            }[m],
        )

    t1, t2, t3 = st.columns(3)
    with t1:
        start_date = st.date_input("Start date (for generated/appended timestamps)", value=datetime(2026, 1, 1).date())
    with t2:
        start_time = st.time_input("Start time", value=datetime(2026, 1, 1, 9, 0, 0).time())
    with t3:
        iv_col, unit_col = st.columns(2)
        with iv_col:
            interval_value = int(st.number_input("Timestamp interval", min_value=1, value=5, step=1))
        with unit_col:
            interval_unit = st.selectbox("Unit", options=list(DEFAULT_INTERVAL_UNITS.keys()), index=1)

    start_dt = datetime.combine(start_date, start_time)

    # Save Profile expander
    with st.expander("Save Current Settings as Reusable Profile", expanded=False):
        p_col1, p_col2 = st.columns([3, 1])
        with p_col1:
            profile_name = st.text_input("Profile name", value="default_strict_profile")
        with p_col2:
            st.write("")
            st.write("")
            if st.button("Save Profile", use_container_width=True):
                prof = GenerationProfile(
                    name=profile_name,
                    operation_mode=operation_mode,
                    row_count=row_count,
                    seed=seed,
                    timestamp_mode=ts_mode,
                    interval_value=interval_value,
                    interval_unit=interval_unit,
                    start_timestamp=start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    sensors=active_configs,
                )
                saved_path = prof.save(PROFILES_DIR)
                st.success(f"Saved profile to `{saved_path.name}`.")

    if st.button("Generate & Validate Synthetic Readings", type="primary", use_container_width=True):
        try:
            result = run_workbook_generation(
                workbook_bytes=wb_bytes,
                sheet_name=sheet_name,
                header_row=header_row,
                operation_mode=operation_mode,
                sensor_configs=active_configs,
                row_count=row_count,
                timestamp_column=timestamp_column,
                timestamp_mode=ts_mode,
                start_timestamp=start_dt,
                interval_value=interval_value,
                interval_unit=interval_unit,
                seed=seed,
                is_xlsm=is_xlsm,
            )
            st.session_state["pipeline_result"] = result
        except Exception as exc:
            st.error(f"Generation failed: {exc}")
            return

    # ------------------------------------------------------------------
    # Step 5 — Preview, Validate & Export
    # ------------------------------------------------------------------
    result: Optional[PipelineResult] = st.session_state.get("pipeline_result")
    if result is None:
        return

    st.header("Step 5 — Preview, Validate & Export")

    v1, v2, v3 = st.columns(3)
    v1.success("Strict Range Validation: PASSED" if result.export_outcome.all_passed else "Validation Issues Detected")
    v2.info("Original Workbook Preservation: ENABLED")
    v3.warning("Synthetic Dataset Notice: Generated values are synthetic, not physical measurements.")

    # Validation summary table
    summary_rows = []
    for name, rep in result.export_outcome.validation_reports.items():
        summary_rows.append(
            {
                "Sensor": name,
                "Status": "PASS" if rep.passed else "FAIL",
                "Rows Written": rep.count,
                "Permitted Min": rep.lower_bound,
                "Observed Min": rep.observed_min,
                "Observed Mean": rep.observed_mean,
                "Observed Max": rep.observed_max,
                "Permitted Max": rep.upper_bound,
                "Max Step Δ": rep.max_step_change,
                "Boundary Hits": rep.boundary_hits_count,
                "Notes": "; ".join(rep.messages),
            }
        )
    st.subheader("Validation Report (Verified After Reopening Exported Workbook)")
    st.dataframe(pd.DataFrame(summary_rows), use_container_width=True)

    # Interactive Charts
    st.subheader("Interactive Visualizations")
    for cfg in active_configs:
        s_res = result.sensor_results[cfg.column_name]
        fig_ts = build_sensor_timeseries_chart(
            config=cfg,
            values=s_res.values,
            timestamps=result.timestamps,
            effective_targets=s_res.effective_targets,
        )
        st.plotly_chart(fig_ts, use_container_width=True)

        c_hist, c_corr = st.columns(2)
        with c_hist:
            fig_hist = build_step_change_histogram(
                values=s_res.values,
                column_name=cfg.column_name,
                max_change=cfg.max_change,
            )
            st.plotly_chart(fig_hist, use_container_width=True)

        if (
            cfg.sensor_type == "humidity"
            and cfg.paired_temp_column
            and cfg.paired_temp_column in result.sensor_results
        ):
            with c_corr:
                t_res = result.sensor_results[cfg.paired_temp_column]
                fig_scatter = build_correlation_scatter(
                    temp_name=cfg.paired_temp_column,
                    temp_values=t_res.values,
                    hum_name=cfg.column_name,
                    hum_values=s_res.values,
                )
                st.plotly_chart(fig_scatter, use_container_width=True)

    # Preview generated Excel table
    st.subheader("Exported Workbook Preview")
    exported_wb = load_workbook_from_source(result.export_outcome.workbook_bytes, keep_vba=is_xlsm)
    exported_insp = inspect_worksheet(exported_wb, result.sheet_name, header_row=result.inspection.header_row)
    st.dataframe(read_sheet_preview(exported_wb, result.sheet_name, exported_insp, max_rows=100), use_container_width=True)

    # Download buttons
    orig_stem = Path(st.session_state["workbook_name"] or "output.xlsx").stem
    ext = ".xlsm" if is_xlsm else ".xlsx"
    mime = (
        "application/vnd.ms-excel.sheet.macroEnabled.12"
        if is_xlsm
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    report_json = json.dumps(
        summarize_validation_reports(result.export_outcome.validation_reports),
        indent=2,
    )

    dl1, dl2 = st.columns(2)
    with dl1:
        st.download_button(
            label=f"Download Completed Workbook ({orig_stem}_generated{ext})",
            data=result.export_outcome.workbook_bytes,
            file_name=f"{orig_stem}_generated{ext}",
            mime=mime,
            type="primary",
            use_container_width=True,
        )
    with dl2:
        st.download_button(
            label="Download Validation Report (.json)",
            data=report_json,
            file_name=f"{orig_stem}_validation_report.json",
            mime="application/json",
            use_container_width=True,
        )


def _render_batch_workflow() -> None:
    st.header("Batch Processing Multiple Workbooks")
    st.write(
        "Apply a saved generation profile (or current sensor configuration) across multiple Excel files "
        "and download a ZIP archive of completed workbooks plus validation reports."
    )

    batch_files = st.file_uploader(
        "Upload multiple Excel workbooks",
        type=["xlsx", "xlsm"],
        accept_multiple_files=True,
        key="batch_uploader",
    )

    current_configs = list(st.session_state.get("sensor_configs", {}).values())
    if not current_configs:
        st.info("Configure sensors in the **Single Workbook Generator** tab (or load a profile in the sidebar) first.")
        return

    b1, b2, b3 = st.columns(3)
    with b1:
        batch_op = st.selectbox(
            "Batch operation",
            options=OPERATION_MODES,
            format_func=lambda m: {
                "fill_empty": "Fill empty cells",
                "replace": "Replace existing values",
                "append": "Append new records",
            }[m],
            key="batch_op",
        )
    with b2:
        batch_rows = int(st.number_input("Row count (replace/append)", min_value=1, value=200, step=50, key="batch_rows"))
    with b3:
        batch_seed = int(st.number_input("Base seed", min_value=0, value=42, step=1, key="batch_seed"))

    if batch_files and st.button("Run Batch Generation", type="primary"):
        zip_buf = io.BytesIO()
        batch_summary = []

        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, file_obj in enumerate(batch_files):
                raw = file_obj.getvalue()
                is_xlsm = file_obj.name.lower().endswith(".xlsm")
                wb = load_workbook_from_source(raw, keep_vba=is_xlsm)
                target_sheet = wb.sheetnames[0]
                insp = inspect_worksheet(wb, target_sheet)
                detected = auto_detect_mapping(insp)
                available_names = {c.name for c in insp.columns}
                applicable = [c for c in current_configs if c.column_name in available_names]

                if not applicable:
                    batch_summary.append({"File": file_obj.name, "Status": "SKIPPED (no matching columns)"})
                    continue

                res = run_workbook_generation(
                    workbook_bytes=raw,
                    sheet_name=target_sheet,
                    header_row=insp.header_row,
                    operation_mode=batch_op,
                    sensor_configs=applicable,
                    row_count=batch_rows,
                    timestamp_column=detected.timestamp_column,
                    timestamp_mode="existing",
                    seed=batch_seed + idx * 1000,
                    is_xlsm=is_xlsm,
                )
                stem = Path(file_obj.name).stem
                ext = ".xlsm" if is_xlsm else ".xlsx"
                zf.writestr(f"{stem}_generated{ext}", res.export_outcome.workbook_bytes)
                zf.writestr(
                    f"{stem}_validation.json",
                    json.dumps(summarize_validation_reports(res.export_outcome.validation_reports), indent=2),
                )
                batch_summary.append(
                    {
                        "File": file_obj.name,
                        "Sheet": target_sheet,
                        "Status": "PASS" if res.export_outcome.all_passed else "FAIL",
                        "Rows": res.export_outcome.written_rows_count,
                    }
                )

        st.dataframe(pd.DataFrame(batch_summary), use_container_width=True)
        st.download_button(
            label="Download Batch Results (.zip)",
            data=zip_buf.getvalue(),
            file_name="batch_generated_workbooks.zip",
            mime="application/zip",
            type="primary",
        )


if __name__ == "__main__":
    main()
