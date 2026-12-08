"""FastAPI backend for Smart Excel Temperature & Humidity Data Generator."""

from __future__ import annotations

import io
import json
import os
import sys
import uuid
import zipfile
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from config.settings import (
    DEFAULT_INTERVAL_UNITS,
    SEASON_OPTIONS,
    SMOOTHNESS_PRESETS,
    GenerationProfile,
    SensorConfig,
)
from config.sqlite_store import SQLiteSettingsStore
from engine.door_study_generator import (
    DoorEvent,
    DoorStudyConfig,
    export_door_study_to_excel,
    generate_door_study,
)
from engine.pipeline import run_workbook_generation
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
    build_door_study_chart,
    build_sensor_timeseries_chart,
    build_step_change_histogram,
)

DB_PATH = (
    Path("/tmp/generator_settings.db")
    if os.environ.get("VERCEL")
    else APP_ROOT / "data" / "generator_settings.db"
)
STATIC_DIR = APP_ROOT / "static"

app = FastAPI(title="Smart Excel Temperature & Humidity Data Generator")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

store = SQLiteSettingsStore(DB_PATH)

# In-memory session caches for uploaded workbooks and generated exports
_WORKBOOK_CACHE: Dict[str, Dict[str, Any]] = {}
_EXPORT_CACHE: Dict[str, Dict[str, Any]] = {}


def _format_cell_preview(
    val: Any,
    col_name: str,
    date_col: Optional[str],
    time_col: Optional[str],
    ts_col: Optional[str],
    decimals_map: Dict[str, int],
) -> Any:
    if val is None:
        return ""
    if col_name == date_col and isinstance(val, (date, datetime)):
        return val.strftime("%d/%m/%Y")
    if col_name == time_col and isinstance(val, (time, datetime)):
        return val.strftime("%H:%M")
    if col_name == ts_col and isinstance(val, datetime):
        return val.strftime("%d/%m/%Y %H:%M")
    if col_name in decimals_map and isinstance(val, (int, float)) and not isinstance(val, bool):
        return f"{float(val):.{decimals_map[col_name]}f}"
    if isinstance(val, datetime):
        return val.strftime("%d/%m/%Y %H:%M")
    if isinstance(val, date):
        return val.strftime("%d/%m/%Y")
    if isinstance(val, time):
        return val.strftime("%H:%M")
    return val


def _format_preview_rows(
    df: Any,
    date_col: Optional[str],
    time_col: Optional[str],
    ts_col: Optional[str],
    decimals_map: Optional[Dict[str, int]] = None,
) -> List[Dict[str, Any]]:
    dec_map = decimals_map or {}
    rows: List[Dict[str, Any]] = []
    for rec in df.to_dict(orient="records"):
        rows.append(
            {
                k: _format_cell_preview(v, k, date_col, time_col, ts_col, dec_map)
                for k, v in rec.items()
            }
        )
    return rows


def _to_json_safe(obj: Any) -> Any:
    """Recursively convert numpy/plotly types to plain JSON-serializable Python types."""
    return json.loads(json.dumps(obj, default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x)))


class SessionSaveRequest(BaseModel):
    sensor_configs: Dict[str, Dict[str, Any]]
    generation_settings: Dict[str, Any]


class DefaultPresetRequest(BaseModel):
    preset: Dict[str, Any]


class ProfileSaveRequest(BaseModel):
    profile: Dict[str, Any]


class GenerateWorkbookRequest(BaseModel):
    workbook_id: str
    sheet_name: str
    header_row: Optional[int] = None
    operation_mode: str = "fill_empty"
    row_count: int = 1000
    seed: Optional[int] = 42
    timestamp_column: Optional[str] = None
    date_column: Optional[str] = None
    time_column: Optional[str] = None
    timestamp_mode: str = "existing"
    start_date: str = "2026-01-01"
    start_time: str = "09:00"
    interval_value: int = 5
    interval_unit: str = "minutes"
    ensure_distinct_column_stats: bool = True
    temp_avg_diff: Optional[float] = None
    hum_avg_diff: Optional[float] = None
    sensor_configs: List[Dict[str, Any]]


class DoorStudyRequest(BaseModel):
    start_date: str = "2026-01-01"
    start_time: str = "09:00"
    row_count: int = 90
    interval_value: int = 1
    interval_unit: str = "minutes"
    num_temp_sensors: int = 2
    num_hum_sensors: int = 2
    decimals: int = 1
    seed: Optional[int] = 42
    include_door_status: bool = True
    temp_sv: float = -20.0
    temp_variation: float = 1.0
    room_temp: float = 25.0
    temp_excursion_intensity: float = 0.22
    temp_recovery_min: float = 2.0
    temp_recovery_max: float = 4.0
    hum_sv: float = 70.0
    hum_variation: float = 3.0
    room_hum: float = 50.0
    hum_behavior: str = "drop_then_spike"
    hum_peak_min: float = 82.0
    hum_peak_max: float = 86.0
    hum_recovery_min: float = 2.0
    hum_recovery_max: float = 4.0
    events: List[Dict[str, str]]


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/state")
def get_initial_state() -> JSONResponse:
    return JSONResponse(
        {
            "default_temp_preset": store.load_default_preset("temperature").to_dict(),
            "default_hum_preset": store.load_default_preset("humidity").to_dict(),
            "last_session_settings": store.load_session_state(),
            "door_study_settings": store.load_kv("door_study_settings"),
            "profiles": store.list_profiles(),
            "smoothness_presets": SMOOTHNESS_PRESETS,
            "seasons": SEASON_OPTIONS,
        }
    )


@app.post("/api/state/session")
def save_session(req: SessionSaveRequest) -> JSONResponse:
    store.save_session_state(
        {
            "sensor_configs": req.sensor_configs,
            "generation_settings": req.generation_settings,
        }
    )
    return JSONResponse({"status": "ok"})


@app.post("/api/state/defaults")
def save_default_preset(req: DefaultPresetRequest) -> JSONResponse:
    cfg = SensorConfig.from_dict(req.preset)
    store.save_default_preset(cfg)
    return JSONResponse({"status": "ok", "preset": cfg.to_dict()})


@app.post("/api/state/reset")
def reset_session() -> JSONResponse:
    store.clear_session_state()
    return JSONResponse({"status": "ok"})


@app.get("/api/profiles/{name}")
def get_profile(name: str) -> JSONResponse:
    prof = store.load_profile(name)
    if prof is None:
        raise HTTPException(status_code=404, detail="Profile not found.")
    return JSONResponse(json.loads(prof.to_json()))


@app.post("/api/profiles")
def save_profile(req: ProfileSaveRequest) -> JSONResponse:
    prof = GenerationProfile.from_json(json.dumps(req.profile))
    store.save_profile(prof)
    return JSONResponse({"status": "ok", "profiles": store.list_profiles()})


@app.delete("/api/profiles/{name}")
def delete_profile(name: str) -> JSONResponse:
    store.delete_profile(name)
    return JSONResponse({"status": "ok", "profiles": store.list_profiles()})


@app.post("/api/workbook/inspect")
async def inspect_workbook_endpoint(
    file: Optional[UploadFile] = File(default=None),
    use_sample: bool = Form(default=False),
    workbook_id: Optional[str] = Form(default=None),
    sheet_name: Optional[str] = Form(default=None),
    header_row: Optional[int] = Form(default=None),
) -> JSONResponse:
    if use_sample:
        raw_bytes = create_template_workbook_bytes()
        filename = "sample_multi_sensor.xlsx"
        is_xlsm = False
        wb_id = str(uuid.uuid4())
        _WORKBOOK_CACHE[wb_id] = {"bytes": raw_bytes, "filename": filename, "is_xlsm": is_xlsm}
    elif file is not None:
        raw_bytes = await file.read()
        filename = file.filename or "workbook.xlsx"
        is_xlsm = filename.lower().endswith(".xlsm")
        wb_id = str(uuid.uuid4())
        _WORKBOOK_CACHE[wb_id] = {"bytes": raw_bytes, "filename": filename, "is_xlsm": is_xlsm}
    elif workbook_id and workbook_id in _WORKBOOK_CACHE:
        entry = _WORKBOOK_CACHE[workbook_id]
        raw_bytes = entry["bytes"]
        filename = entry["filename"]
        is_xlsm = entry["is_xlsm"]
        wb_id = workbook_id
    else:
        raise HTTPException(status_code=400, detail="Upload an Excel file or load the sample workbook.")

    wb = load_workbook_from_source(raw_bytes, keep_vba=is_xlsm, data_only=False)
    target_sheet = sheet_name if (sheet_name and sheet_name in wb.sheetnames) else wb.sheetnames[0]
    ws = wb[target_sheet]
    resolved_hdr = header_row if header_row is not None else detect_header_row(ws)
    inspection = inspect_worksheet(wb, sheet_name=target_sheet, header_row=resolved_hdr)
    detected = auto_detect_mapping(inspection)

    preview_df = read_sheet_preview(wb, target_sheet, inspection, max_rows=50)
    preview_rows = _format_preview_rows(
        preview_df,
        date_col=detected.date_column,
        time_col=detected.time_column,
        ts_col=detected.timestamp_column,
    )

    return JSONResponse(
        {
            "workbook_id": wb_id,
            "filename": filename,
            "is_xlsm": is_xlsm,
            "sheetnames": wb.sheetnames,
            "selected_sheet": target_sheet,
            "header_row": inspection.header_row,
            "max_row": ws.max_row or 1,
            "data_row_count": inspection.data_row_count,
            "columns": [c.name for c in inspection.columns],
            "detected": {
                "date_column": detected.date_column,
                "time_column": detected.time_column,
                "timestamp_column": detected.timestamp_column,
                "temperature_columns": detected.temperature_columns,
                "humidity_columns": detected.humidity_columns,
                "suggested_pairs": detected.suggested_pairs,
            },
            "preview_columns": list(preview_df.columns),
            "preview_rows": preview_rows,
        }
    )


@app.post("/api/workbook/generate")
def generate_workbook_endpoint(req: GenerateWorkbookRequest) -> JSONResponse:
    if req.workbook_id not in _WORKBOOK_CACHE:
        raise HTTPException(status_code=404, detail="Workbook session expired. Please re-upload or load sample.")
    entry = _WORKBOOK_CACHE[req.workbook_id]

    try:
        start_dt = datetime.strptime(f"{req.start_date} {req.start_time}", "%Y-%m-%d %H:%M")
    except ValueError:
        start_dt = datetime(2026, 1, 1, 9, 0)

    configs = [SensorConfig.from_dict(c) for c in req.sensor_configs]
    if not configs:
        raise HTTPException(status_code=400, detail="Select at least one Temperature or Humidity column.")

    try:
        result = run_workbook_generation(
            workbook_bytes=entry["bytes"],
            sheet_name=req.sheet_name,
            header_row=req.header_row,
            operation_mode=req.operation_mode,
            sensor_configs=configs,
            row_count=req.row_count,
            timestamp_column=req.timestamp_column,
            date_column=req.date_column,
            time_column=req.time_column,
            timestamp_mode=req.timestamp_mode,
            start_timestamp=start_dt,
            interval_value=req.interval_value,
            interval_unit=req.interval_unit,
            date_format="dd/mm/yyyy",
            time_format="hh:mm",
            seed=req.seed,
            is_xlsm=entry["is_xlsm"],
            ensure_distinct_column_stats=req.ensure_distinct_column_stats,
            temp_avg_diff=req.temp_avg_diff,
            hum_avg_diff=req.hum_avg_diff,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Persist latest settings in SQLite
    store.save_session_state(
        {
            "sensor_configs": {c.column_name: c.to_dict() for c in configs},
            "generation_settings": {
                "operation_mode": req.operation_mode,
                "row_count": req.row_count,
                "seed": req.seed,
                "timestamp_mode": req.timestamp_mode,
                "interval_value": req.interval_value,
                "interval_unit": req.interval_unit,
                "start_timestamp": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "ensure_distinct_column_stats": req.ensure_distinct_column_stats,
                "use_avg_diff": req.temp_avg_diff is not None or req.hum_avg_diff is not None,
                "temp_avg_diff": req.temp_avg_diff if req.temp_avg_diff is not None else 1.0,
                "hum_avg_diff": req.hum_avg_diff if req.hum_avg_diff is not None else 3.0,
            },
        }
    )

    # Overall Min/Max/Avg & Difference summary
    overall_summary = []
    for s_type, label, unit in [
        ("temperature", "Temperature (All Columns)", "°C"),
        ("humidity", "Humidity (All Columns)", "%"),
    ]:
        group_vals: List[float] = []
        col_avgs: List[float] = []
        for s_res in result.sensor_results.values():
            if s_res.sensor_type == s_type and s_res.values:
                group_vals.extend(s_res.values)
                col_avgs.append(sum(s_res.values) / len(s_res.values))
        if group_vals:
            ov_min = min(group_vals)
            ov_max = max(group_vals)
            ov_avg = sum(group_vals) / len(group_vals)
            min_col_avg = min(col_avgs)
            max_col_avg = max(col_avgs)
            overall_summary.append(
                {
                    "group": label,
                    "unit": unit,
                    "overall_min": round(ov_min, 2),
                    "overall_max": round(ov_max, 2),
                    "overall_avg": round(ov_avg, 2),
                    "max_min_diff": round(ov_max - ov_min, 2),
                    "min_sensor_avg": round(min_col_avg, 2),
                    "max_sensor_avg": round(max_col_avg, 2),
                    "avg_diff": round(max_col_avg - min_col_avg, 2),
                }
            )

    # Build Plotly charts
    charts = []
    for cfg in configs:
        s_res = result.sensor_results[cfg.column_name]
        fig_ts = build_sensor_timeseries_chart(
            config=cfg,
            values=s_res.values,
            timestamps=result.timestamps,
            effective_targets=s_res.effective_targets,
        )
        fig_hist = build_step_change_histogram(
            values=s_res.values,
            column_name=cfg.column_name,
            max_change=cfg.max_change,
        )
        item: Dict[str, Any] = {
            "column_name": cfg.column_name,
            "timeseries": _to_json_safe(fig_ts.to_plotly_json()),
            "histogram": _to_json_safe(fig_hist.to_plotly_json()),
        }
        if (
            cfg.sensor_type == "humidity"
            and cfg.paired_temp_column
            and cfg.paired_temp_column in result.sensor_results
        ):
            t_res = result.sensor_results[cfg.paired_temp_column]
            fig_scatter = build_correlation_scatter(
                temp_name=cfg.paired_temp_column,
                temp_values=t_res.values,
                hum_name=cfg.column_name,
                hum_values=s_res.values,
            )
            item["scatter"] = _to_json_safe(fig_scatter.to_plotly_json())
        charts.append(item)

    exported_wb = load_workbook_from_source(result.export_outcome.workbook_bytes, keep_vba=entry["is_xlsm"])
    exported_insp = inspect_worksheet(exported_wb, result.sheet_name, header_row=result.inspection.header_row)
    exported_df = read_sheet_preview(exported_wb, result.sheet_name, exported_insp, max_rows=100)
    dec_map = {c.column_name: c.decimals for c in configs}
    preview_rows = _format_preview_rows(
        exported_df,
        date_col=req.date_column,
        time_col=req.time_column,
        ts_col=req.timestamp_column,
        decimals_map=dec_map,
    )

    report_payload = summarize_validation_reports(result.export_outcome.validation_reports)
    report_payload["overall_summary"] = overall_summary

    export_id = str(uuid.uuid4())
    stem = Path(entry["filename"]).stem
    ext = ".xlsm" if entry["is_xlsm"] else ".xlsx"
    _EXPORT_CACHE[export_id] = {
        "bytes": result.export_outcome.workbook_bytes,
        "filename": f"{stem}_generated{ext}",
        "is_xlsm": entry["is_xlsm"],
        "report_json": json.dumps(report_payload, indent=2),
        "report_filename": f"{stem}_validation_report.json",
    }

    return JSONResponse(
        {
            "export_id": export_id,
            "all_passed": result.export_outcome.all_passed,
            "overall_summary": overall_summary,
            "validation_reports": report_payload["sensors"],
            "charts": charts,
            "preview_columns": list(exported_df.columns),
            "preview_rows": preview_rows,
        }
    )


@app.get("/api/export/workbook/{export_id}")
def download_workbook(export_id: str) -> Response:
    if export_id not in _EXPORT_CACHE:
        raise HTTPException(status_code=404, detail="Export expired. Please generate again.")
    item = _EXPORT_CACHE[export_id]
    mime = (
        "application/vnd.ms-excel.sheet.macroEnabled.12"
        if item["is_xlsm"]
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        content=item["bytes"],
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{item["filename"]}"'},
    )


@app.get("/api/export/report/{export_id}")
def download_report(export_id: str) -> Response:
    if export_id not in _EXPORT_CACHE:
        raise HTTPException(status_code=404, detail="Export expired.")
    item = _EXPORT_CACHE[export_id]
    return Response(
        content=item["report_json"],
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{item["report_filename"]}"'},
    )


@app.post("/api/door-study/generate")
def generate_door_study_endpoint(req: DoorStudyRequest) -> JSONResponse:
    try:
        start_dt = datetime.strptime(f"{req.start_date} {req.start_time}", "%Y-%m-%d %H:%M")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid start date or time.") from exc

    parsed_events: List[DoorEvent] = []
    for idx, ev in enumerate(req.events, start=1):
        try:
            o_dt = datetime.strptime(f"{ev['open_date'].strip()} {ev['open_time'].strip()}", "%d/%m/%Y %H:%M")
            c_dt = datetime.strptime(f"{ev['close_date'].strip()} {ev['close_time'].strip()}", "%d/%m/%Y %H:%M")
            parsed_events.append(DoorEvent(open_dt=o_dt, close_dt=c_dt))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid Door Event #{idx}: {exc}") from exc

    iv_sec = req.interval_value * DEFAULT_INTERVAL_UNITS.get(req.interval_unit, 60)
    study_cfg = DoorStudyConfig(
        start_dt=start_dt,
        row_count=req.row_count,
        interval_seconds=iv_sec,
        temp_sv=req.temp_sv,
        temp_variation=req.temp_variation,
        room_temp=req.room_temp,
        temp_excursion_intensity=req.temp_excursion_intensity,
        temp_recovery_minutes=req.temp_recovery_min,
        temp_recovery_max_minutes=req.temp_recovery_max,
        hum_sv=req.hum_sv,
        hum_variation=req.hum_variation,
        room_hum=req.room_hum,
        hum_behavior=req.hum_behavior,
        hum_peak_target=req.hum_peak_min,
        hum_peak_max_target=req.hum_peak_max,
        hum_recovery_minutes=req.hum_recovery_min,
        hum_recovery_max_minutes=req.hum_recovery_max,
        num_temp_sensors=req.num_temp_sensors,
        num_hum_sensors=req.num_hum_sensors,
        decimals=req.decimals,
        seed=req.seed,
    )

    try:
        res = generate_door_study(study_cfg, parsed_events)
        excel_bytes = export_door_study_to_excel(
            res,
            study_cfg,
            include_door_status=req.include_door_status,
            date_format="dd/mm/yyyy",
            time_format="hh:mm",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Persist Door Study configuration in SQLite
    store.save_kv("door_study_settings", req.model_dump())

    temp_fig = build_door_study_chart(
        timestamps=res.timestamps,
        series_dict=res.temp_series,
        title=f"Temperature Response (SV {study_cfg.temp_sv}°C · Room {study_cfg.room_temp}°C)",
        y_title="Temperature (°C)",
        set_value=study_cfg.temp_sv,
        room_value=study_cfg.room_temp,
        events=res.events,
        is_temperature=True,
    )
    hum_fig = (
        build_door_study_chart(
            timestamps=res.timestamps,
            series_dict=res.hum_series,
            title=f"Humidity Response (SV {study_cfg.hum_sv}% · Pattern: {study_cfg.hum_behavior})",
            y_title="Relative Humidity (%)",
            set_value=study_cfg.hum_sv,
            room_value=study_cfg.room_hum,
            events=res.events,
            is_temperature=False,
        )
        if res.hum_series
        else None
    )

    preview_cols = ["Date", "Time"] + (["Door_Status"] if req.include_door_status else [])
    preview_cols += list(res.temp_series.keys()) + list(res.hum_series.keys())
    preview_rows: List[Dict[str, Any]] = []
    for i, ts in enumerate(res.timestamps[:150]):
        row: Dict[str, Any] = {
            "Date": ts.strftime("%d/%m/%Y"),
            "Time": ts.strftime("%H:%M"),
        }
        if req.include_door_status:
            row["Door_Status"] = res.door_states[i]
        for k, vals in res.temp_series.items():
            row[k] = f"{vals[i]:.{study_cfg.decimals}f}"
        for k, vals in res.hum_series.items():
            row[k] = f"{vals[i]:.{study_cfg.decimals}f}"
        preview_rows.append(row)

    export_id = str(uuid.uuid4())
    _EXPORT_CACHE[export_id] = {
        "bytes": excel_bytes,
        "filename": "door_open_close_study.xlsx",
        "is_xlsm": False,
    }

    return JSONResponse(
        {
            "export_id": export_id,
            "temp_chart": _to_json_safe(temp_fig.to_plotly_json()),
            "hum_chart": _to_json_safe(hum_fig.to_plotly_json()) if hum_fig else None,
            "event_recovery_minutes": res.event_recovery_minutes,
            "preview_columns": preview_cols,
            "preview_rows": preview_rows,
        }
    )


@app.post("/api/batch/generate")
async def batch_generate_endpoint(
    files: List[UploadFile] = File(...),
    operation_mode: str = Form(default="fill_empty"),
    row_count: int = Form(default=200),
    seed: int = Form(default=42),
    sensor_configs_json: str = Form(...),
    ensure_distinct_column_stats: bool = Form(default=True),
) -> JSONResponse:
    raw_configs = json.loads(sensor_configs_json)
    configs = [SensorConfig.from_dict(c) for c in raw_configs]
    if not configs:
        raise HTTPException(status_code=400, detail="Configure sensors in Single Workbook first.")

    zip_buf = io.BytesIO()
    summary: List[Dict[str, Any]] = []

    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, file_obj in enumerate(files):
            raw = await file_obj.read()
            fname = file_obj.filename or f"file_{idx + 1}.xlsx"
            is_xlsm = fname.lower().endswith(".xlsm")
            wb = load_workbook_from_source(raw, keep_vba=is_xlsm)
            target_sheet = wb.sheetnames[0]
            insp = inspect_worksheet(wb, target_sheet)
            detected = auto_detect_mapping(insp)
            available = {c.name for c in insp.columns}
            applicable = [c for c in configs if c.column_name in available]
            if not applicable:
                summary.append({"file": fname, "sheet": target_sheet, "status": "SKIPPED", "rows": 0})
                continue

            res = run_workbook_generation(
                workbook_bytes=raw,
                sheet_name=target_sheet,
                header_row=insp.header_row,
                operation_mode=operation_mode,
                sensor_configs=applicable,
                row_count=row_count,
                timestamp_column=detected.timestamp_column,
                date_column=detected.date_column,
                time_column=detected.time_column,
                timestamp_mode="existing",
                date_format="dd/mm/yyyy",
                time_format="hh:mm",
                seed=seed + idx * 1000,
                is_xlsm=is_xlsm,
                ensure_distinct_column_stats=ensure_distinct_column_stats,
            )
            stem = Path(fname).stem
            ext = ".xlsm" if is_xlsm else ".xlsx"
            zf.writestr(f"{stem}_generated{ext}", res.export_outcome.workbook_bytes)
            zf.writestr(
                f"{stem}_validation.json",
                json.dumps(summarize_validation_reports(res.export_outcome.validation_reports), indent=2),
            )
            summary.append(
                {
                    "file": fname,
                    "sheet": target_sheet,
                    "status": "PASS" if res.export_outcome.all_passed else "FAIL",
                    "rows": res.export_outcome.written_rows_count,
                }
            )

    export_id = str(uuid.uuid4())
    _EXPORT_CACHE[export_id] = {
        "bytes": zip_buf.getvalue(),
        "filename": "batch_generated_workbooks.zip",
        "is_xlsm": False,
    }
    return JSONResponse({"export_id": export_id, "summary": summary})
