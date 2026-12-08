# Smart Excel Temperature & Humidity Data Generator (Strict Range Mode)

A modular Python & Streamlit application that generates realistic synthetic temperature and humidity readings strictly inside user-defined bounds (`target ± variation`), with bounded mean-reverting fluctuations, timestamp awareness, multi-sensor support, and structure-preserving Excel export.

> **Synthetic Data Notice:** This tool generates synthetic readings for simulation, testing, and analysis. Keep generated datasets identified as synthetic rather than verified measurements of physical conditions.

## Project Structure

```text
smart_excel_generator/
├── app.py
├── config/
│   └── settings.py
├── engine/
│   ├── random_generator.py
│   ├── temperature_generator.py
│   ├── humidity_generator.py
│   ├── seasonal_generator.py
│   ├── timestamp_handler.py
│   ├── validation.py
│   └── pipeline.py
├── excel/
│   ├── excel_reader.py
│   ├── column_mapper.py
│   └── excel_writer.py
├── visualization/
│   └── charts.py
├── tests/
│   ├── test_generator.py
│   ├── test_ranges.py
│   └── test_excel.py
├── requirements.txt
└── README.md
```

## Quick Start

```bash
cd smart_excel_generator
pip install -r requirements.txt
streamlit run app.py
```

## Running Tests

```bash
pytest -v
```
