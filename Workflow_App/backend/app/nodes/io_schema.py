# app/nodes/io_schema.py
# Single source of truth for each node's mappable inputs and outputs.
# Add an entry here to make a new node type mappable; unlisted nodes use the default.

from __future__ import annotations


def _docs_text(result: dict):
    docs = result.get("docs") or []
    return "\n\n".join(d.page_content for d in docs)

def _cv_path(*path):
    """Resolve a nested key/index path inside result['current_value'] (used by JSON-returning nodes)."""
    def resolve(r):
        cur = r.get("current_value")
        for key in path:
            if isinstance(key, int):
                if not isinstance(cur, (list, tuple)) or key >= len(cur):
                    return None
                cur = cur[key]
            else:
                if not isinstance(cur, dict):
                    return None
                cur = cur.get(key)
        return cur
    return resolve

def _data_path(*path):
    """Resolve a nested key path inside result['data']."""
    def resolve(r):
        cur = r.get("data")
        for key in path:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(key)
        return cur
    return resolve

_NLP_INPUTS = [
    {"key": "text",      "label": "Input Text",            "state_key": "current_value"},
    {"key": "documents", "label": "Documents / Text List", "state_key": "nlp_documents", "transient": True},
    {"key": "context",   "label": "Context",               "state_key": "nlp_context",   "transient": True},
    {"key": "question",  "label": "Question",              "state_key": "nlp_question",  "transient": True},
    {"key": "audio",     "label": "Audio File(s)",         "state_key": "nlp_audio",    "transient": True},
]


def _nlp_fixed():
    return [
        {"key": "result",     "label": "Full Response (JSON)", "resolve": lambda r: r.get("current_value")},
        {"key": "input_text", "label": "Input Text",           "resolve": _cv_path("input_text")},
        {"key": "metadata",   "label": "Execution Metadata",   "resolve": _cv_path("execution_metadata")},
        {"key": "errors",     "label": "Feature Errors",       "resolve": _cv_path("errors")},
    ]


def _nlp_io(config):
    from app.nlp.registry import LABELS, selected_features
    outs = _nlp_fixed()
    for f in selected_features(config):
        outs.append({"key": f, "label": LABELS[f], "resolve": _cv_path("results", f)})
    return {"inputs": _NLP_INPUTS, "outputs": outs}

_LT_INPUTS = [
    {"key": "value", "label": "Input Text", "state_key": "current_value"},
]


def _lt_fixed():
    return [
        {"key": "result",          "label": "Full Response (JSON)",  "resolve": lambda r: r.get("current_value")},
        {"key": "original_text",   "label": "Original Text",         "resolve": _cv_path("original_text")},
        {"key": "source_name",     "label": "Source Language Name",  "resolve": _cv_path("source_language", "name")},
        {"key": "source_code",     "label": "Source Language Code",  "resolve": _cv_path("source_language", "code")},
        {"key": "translations",    "label": "All Translations",      "resolve": _cv_path("translations")},
        {"key": "errors",          "label": "Translation Errors",    "resolve": _cv_path("errors")},
        {"key": "status",          "label": "Status",                "resolve": _cv_path("status")},
    ]


def _lt_io(config):
    from app.nodes.language_translator import language_name, selected_codes
    outs = _lt_fixed()
    for code in selected_codes(config):
        outs.append({
            "key": "translation_" + code.replace("-", "_"),
            "label": f"{language_name(code)} Translation",
            "resolve": _cv_path("translations", code, "text"),
        })
    return {"inputs": _LT_INPUTS, "outputs": outs}

_WS_INPUTS = [
    {"key": "url", "label": "URL", "state_key": "current_value"},
]


def _ws_outputs():
    return [
        {"key": "text",                     "label": "Scraped Text",             "resolve": _cv_path("text")},
        {"key": "title",                    "label": "Page Title",               "resolve": _cv_path("title")},
        {"key": "url",                      "label": "Original URL",             "resolve": _cv_path("url")},
        {"key": "final_url",                "label": "Final URL",                "resolve": _cv_path("final_url")},
        {"key": "status_code",              "label": "HTTP Status Code",         "resolve": _cv_path("status_code")},
        {"key": "html",                     "label": "HTML",                     "resolve": _cv_path("html")},
        {"key": "metadata",                 "label": "Metadata",                 "resolve": _cv_path("metadata")},
        {"key": "links",                    "label": "Links",                    "resolve": _cv_path("links")},
        {"key": "images",                   "label": "Images",                   "resolve": _cv_path("images")},
        {"key": "saved_file",               "label": "Saved File (object)",      "resolve": _cv_path("saved_file")},
        {"key": "saved_filename",           "label": "Saved Filename",           "resolve": _cv_path("saved_file", "filename")},
        {"key": "saved_path",               "label": "Saved Path",               "resolve": _cv_path("saved_file", "path")},
        {"key": "character_count",          "label": "Character Count",          "resolve": _cv_path("character_count")},
        {"key": "original_character_count", "label": "Original Character Count", "resolve": _cv_path("original_character_count")},
        {"key": "max_characters",           "label": "Max Characters",           "resolve": _cv_path("max_characters")},
        {"key": "truncated",                "label": "Text Truncated",           "resolve": _cv_path("truncated")},
        {"key": "technique",                "label": "Technique",                "resolve": _cv_path("technique")},
        {"key": "status",                   "label": "Status",                   "resolve": _cv_path("status")},
        {"key": "result",                   "label": "Full Response (JSON)",     "resolve": lambda r: r.get("current_value")},
    ]

_AE_INPUTS = [
    {"key": "audio", "label": "Audio (asset id / file object)", "state_key": "current_value"},
]
_AE_OUTPUTS = [
    {"key": "text",           "label": "Transcription Text",    "resolve": _cv_path("transcription", "text")},
    {"key": "language_name",  "label": "Detected Language",     "resolve": _cv_path("transcription", "language", "name")},
    {"key": "language_code",  "label": "Language Code",         "resolve": _cv_path("transcription", "language", "code")},
    {"key": "audio_asset_id", "label": "Audio Asset ID",        "resolve": _cv_path("audio_asset_id")},
    {"key": "filename",       "label": "Filename",              "resolve": _cv_path("filename")},
    {"key": "model",          "label": "Whisper Model",         "resolve": _cv_path("model")},
    {"key": "duration",       "label": "Duration (seconds)",    "resolve": _cv_path("duration_seconds")},
    {"key": "status",         "label": "Status",                "resolve": _cv_path("status")},
    {"key": "result",         "label": "Full Response (JSON)",  "resolve": lambda r: r.get("current_value")},
]

def _to_primary(r):
    """Single image -> extracted text; several images -> JSON object keyed by filename."""
    cv = r.get("current_value") or {}
    if (cv.get("image_count") or 1) > 1:
        return cv.get("results")
    return (cv.get("ocr") or {}).get("text")

_TO_INPUTS = [
    {"key": "image", "label": "Image (asset id / image object)", "state_key": "image_input", "transient": True},
]
_TO_OUTPUTS = [
    {"key": "text",                     "label": "Extracted Text (JSON by filename if several images)", "resolve": _to_primary},
    {"key": "results",                  "label": "Results by Filename (JSON)", "resolve": _cv_path("results")},
    {"key": "combined_text",            "label": "Combined Text",           "resolve": _cv_path("ocr", "text")},
    {"key": "ocr",                      "label": "OCR Result (object)",     "resolve": _cv_path("ocr")},
    {"key": "language",                 "label": "OCR Language",            "resolve": _cv_path("ocr", "language")},
    {"key": "psm",                      "label": "Page Segmentation Mode",  "resolve": _cv_path("ocr", "psm")},
    {"key": "average_confidence",       "label": "Average Confidence",      "resolve": _cv_path("ocr", "average_confidence")},
    {"key": "regions",                  "label": "Word Regions (array)",    "resolve": _cv_path("ocr", "regions")},
    {"key": "lines",                    "label": "Text Lines (array)",      "resolve": _cv_path("ocr", "lines")},
    {"key": "orientation",              "label": "Orientation",             "resolve": _cv_path("ocr", "orientation")},
    {"key": "image_asset_id",           "label": "Image Asset ID",          "resolve": _cv_path("image_asset_id")},
    {"key": "filename",                 "label": "Filename",                "resolve": _cv_path("filename")},
    {"key": "processed_image_asset_id", "label": "Processed Image Asset ID", "resolve": _cv_path("processed_image_asset_id")},
    {"key": "processing",               "label": "Processing / Coordinate Transform", "resolve": _cv_path("processing")},
    {"key": "images",                   "label": "Per-image Results (array)", "resolve": _cv_path("images")},
    {"key": "image_count",              "label": "Image Count",             "resolve": _cv_path("image_count")},
    {"key": "texts",                    "label": "Text of Each Image (array)", "resolve": _cv_path("texts")},
    {"key": "filenames",                "label": "Filenames (array)",       "resolve": _cv_path("filenames")},
    {"key": "image_asset_ids",          "label": "Image Asset IDs (array)", "resolve": _cv_path("image_asset_ids")},
    {"key": "skew_angle",               "label": "Skew Angle",              "resolve": _cv_path("processing", "skew", "angle")},
    {"key": "pixel_analysis",           "label": "Pixel Box Analysis",      "resolve": _cv_path("pixel_analysis")},
    {"key": "status",                   "label": "Status",                  "resolve": _cv_path("status")},
    {"key": "result",                   "label": "Full Response (JSON)",    "resolve": lambda r: r.get("current_value")},
]

NODE_IO: dict[str, dict] = {
    "start": {
        "inputs": [
            {"key": "input", "label": "Start Input", "state_key": "input"},
        ],
        "outputs": [
            {"key": "output", "label": "Start Output", "resolve": lambda r: r.get("current_value")},
            {"key": "files", "label": "Uploaded Files", "resolve": lambda r: r.get("files")},
            {"key": "audio_asset_id", "label": "Audio Asset ID", "resolve": lambda r: r.get("audio_asset_id")},
            {"key": "audio_assets", "label": "Audio Assets", "resolve": lambda r: r.get("audio_assets")},
            {"key": "image_asset_id", "label": "Image Asset ID", "resolve": lambda r: r.get("image_asset_id")},
            {"key": "image_assets", "label": "Image Assets", "resolve": lambda r: r.get("image_assets")},
        ],
    },
    "type_converter": {
        "inputs": [
            {"key": "value", "label": "Value to Convert", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "converted", "label": "Converted Value", "resolve": lambda r: r.get("current_value")},
            {
                "key": "converted_type",
                "label": "Converted Type",
                "resolve": lambda r: (r.get("data") or {}).get("converted_type"),
            },
        ],
    },
    "output": {
        "inputs": [
            {"key": "value", "label": "Output Value", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "final_output", "label": "Final Output", "resolve": lambda r: r.get("final_output")},
        ],
    },
    "rag_retrieve": {
        "inputs": [
            {"key": "question", "label": "Question / Query", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "documents", "label": "Retriever Output", "resolve": _docs_text},
            {
                "key": "average_confidence",
                "label": "Average Confidence",
                "resolve": lambda r: (r.get("data") or {}).get("average_confidence"),
            },
        ],
    },
    "rag_generate": {
        "inputs": [
            {"key": "question", "label": "Question", "state_key": "current_value"},
            {"key": "context", "label": "Context", "state_key": "variable_context", "transient": True},
        ],
        "outputs": [
            {"key": "answer", "label": "Generate Answer", "resolve": lambda r: r.get("current_value")},
            {
                "key": "confidence",
                "label": "Confidence",
                "resolve": lambda r: (r.get("data") or {}).get("confidence"),
            },
        ],
    },

        "base64": {
        "inputs": [
            {"key": "value", "label": "Input Text", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "result", "label": "Encoded / Decoded Text", "resolve": lambda r: r.get("current_value")},
        ],
    },
    "geo_temperature": {
        "inputs": [
            {"key": "latitude",  "label": "Latitude",  "state_key": "geo_latitude",  "transient": True},
            {"key": "longitude", "label": "Longitude", "state_key": "geo_longitude", "transient": True},
        ],
        "outputs": [
            {"key": "weather",     "label": "Full Response (JSON)",  "resolve": lambda r: r.get("current_value")},
            {"key": "temperature", "label": "Current Temperature °C", "resolve": _cv_path("data", "current", "temperature_c")},
            {"key": "wind_speed",  "label": "Current Wind Speed",    "resolve": _cv_path("data", "current", "wind_speed")},
            {"key": "location",    "label": "Location",              "resolve": _cv_path("data", "location", "display")},
        ],
    },
    "geo_location": {
        "inputs": [
            {"key": "location_name", "label": "Location Name / Address", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "location",     "label": "Full Response (JSON)", "resolve": lambda r: r.get("current_value")},
            {"key": "latitude",     "label": "Latitude",             "resolve": _cv_path("data", "latitude")},
            {"key": "longitude",    "label": "Longitude",            "resolve": _cv_path("data", "longitude")},
            {"key": "display_name", "label": "Display Name",         "resolve": _cv_path("data", "display_name")},
        ],
    },
    "python_functions": {
        "inputs": [
            {"key": "inputs", "label": "Inputs", "state_key": "python_inputs", "transient": True},
        ],
        "outputs": [
            {"key": "result", "label": "Function Result", "resolve": lambda r: r.get("current_value")},
            {"key": "stdout", "label": "Captured Stdout", "resolve": _data_path("python_stdout")},
        ],
    },
    "time_operation": {
        "inputs": [
            {"key": "value", "label": "Pass-through Value", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "value", "label": "Pass-through Value", "resolve": lambda r: r.get("current_value")},
            {"key": "status", "label": "Wait Status", "resolve": _data_path("time_operation", "status")},
            {"key": "elapsed_seconds", "label": "Elapsed Seconds", "resolve": _data_path("time_operation", "elapsed_seconds")},
            {"key": "completed_at", "label": "Completed At", "resolve": _data_path("time_operation", "completed_at")},
        ],
    },
    "file_reader": {
        "inputs": [
            {"key": "files", "label": "File Reference(s)", "state_key": "file_input", "transient": True},
        ],
        "outputs": [
            {"key": "content",  "label": "Content",           "resolve": _cv_path("content")},
            {"key": "metadata", "label": "Metadata",          "resolve": _cv_path("metadata")},
            {"key": "results",  "label": "Structured Results", "resolve": _cv_path("results")},
            {"key": "language", "label": "Language",          "resolve": _cv_path("language")},
            {"key": "result",   "label": "Full Result (JSON)", "resolve": lambda r: r.get("current_value")},
        ],
    },
    "hitl": {
        "inputs": [
            {"key": "value", "label": "Input Value", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "result",      "label": "Full Result (JSON)", "resolve": lambda r: r.get("current_value")},
            {"key": "status",      "label": "Status",             "resolve": _cv_path("status")},
            {"key": "values",      "label": "Original Values",    "resolve": _cv_path("values")},
            {"key": "suggestions", "label": "Suggestions",        "resolve": _cv_path("suggestions")},
            {"key": "responses",   "label": "Responses",          "resolve": _cv_path("responses")},
        ],
    },
        "if_else": {
        "inputs": [
            {"key": "value", "label": "Input Value", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "result",  "label": "Pass-through Value",   "resolve": lambda r: r.get("current_value")},
            {"key": "matched", "label": "Matched (True/False)", "resolve": _data_path("if_else", "matched")},
            {"key": "branch",  "label": "Branch",               "resolve": _data_path("if_else", "branch")},
        ],
    },
    "switch": {
        "inputs": [
            {"key": "value", "label": "Switch Input", "state_key": "current_value"},
        ],
        "outputs": [
            {"key": "result",       "label": "Input Value",  "resolve": lambda r: r.get("current_value")},
            {"key": "matched",      "label": "Matched",      "resolve": _data_path("switch", "matched")},
            {"key": "matched_case", "label": "Matched Case", "resolve": _data_path("switch", "matched_case")},
            {"key": "branch",       "label": "Branch",       "resolve": _data_path("switch", "branch")},
            {"key": "label",        "label": "Branch Label", "resolve": _data_path("switch", "label")},
        ],
    },
        "aqi": {
        "inputs": [
            {"key": "country", "label": "Country",         "state_key": "aqi_country", "transient": True},
            {"key": "state",   "label": "State",           "state_key": "aqi_state",   "transient": True},
            {"key": "city",    "label": "City / District", "state_key": "aqi_city",    "transient": True},
        ],
        "outputs": [
            {"key": "result",      "label": "Full Response (JSON)",  "resolve": lambda r: r.get("current_value")},
            {"key": "aqi",         "label": "AQI",                   "resolve": _cv_path("aqi")},
            {"key": "category",    "label": "Air Quality Category",  "resolve": _cv_path("category")},
            {"key": "pm25",        "label": "PM2.5",                 "resolve": _cv_path("pollutants", "pm25", "value")},
            {"key": "pm10",        "label": "PM10",                  "resolve": _cv_path("pollutants", "pm10", "value")},
            {"key": "co",          "label": "Carbon Monoxide",       "resolve": _cv_path("pollutants", "co", "value")},
            {"key": "no2",         "label": "Nitrogen Dioxide",      "resolve": _cv_path("pollutants", "no2", "value")},
            {"key": "so2",         "label": "Sulfur Dioxide",        "resolve": _cv_path("pollutants", "so2", "value")},
            {"key": "o3",          "label": "Ozone",                 "resolve": _cv_path("pollutants", "o3", "value")},
            {"key": "temperature", "label": "Temperature °C",        "resolve": _cv_path("weather", "temperature_c")},
            {"key": "humidity",    "label": "Humidity %",            "resolve": _cv_path("weather", "humidity_pct")},
            {"key": "wind_speed",  "label": "Wind Speed",            "resolve": _cv_path("weather", "wind_speed")},
            {"key": "url",         "label": "Source URL",            "resolve": _cv_path("url")},
            {"key": "files",       "label": "Downloaded Files",      "resolve": _cv_path("download", "files")},
        ],
    },
    "nlp": {
        "dynamic": _nlp_io,
        "inputs": _NLP_INPUTS,
        "outputs": _nlp_fixed(),
    },
        "search_urls": {
        "inputs": [
            {"key": "query", "label": "Search Query",     "state_key": "search_query", "transient": True},
            {"key": "regex", "label": "URL Regex Filter", "state_key": "search_regex", "transient": True},
        ],
        "outputs": [
            {"key": "result",         "label": "Full Response (JSON)", "resolve": lambda r: r.get("current_value")},
            {"key": "results",        "label": "Results (array)",      "resolve": _cv_path("results")},
            {"key": "urls",           "label": "URLs (array)",         "resolve": _cv_path("urls")},
            {"key": "first_url",      "label": "First URL",            "resolve": _cv_path("urls", 0)},
            {"key": "query",          "label": "Query",                "resolve": _cv_path("query")},
            {"key": "provider",       "label": "Provider",             "resolve": _cv_path("provider")},
            {"key": "requested_count", "label": "Requested Count",     "resolve": _cv_path("requested_count")},
            {"key": "returned_count", "label": "Returned Count",       "resolve": _cv_path("returned_count")},
            {"key": "status",         "label": "Status",               "resolve": _cv_path("status")},
            {"key": "message",        "label": "Message",              "resolve": _cv_path("message")},
        ],
    },
    "ollama": {
        "inputs": [
            {"key": "question", "label": "Question", "state_key": "current_value"},
            {"key": "context", "label": "Context", "state_key": "variable_context", "transient": True},
        ],
        "outputs": [
            {"key": "response", "label": "Ollama Response", "resolve": lambda r: r.get("current_value")},
            {"key": "documents", "label": "Retriever Output", "resolve": _docs_text},
            {
                "key": "average_confidence",
                "label": "Average Confidence",
                "resolve": lambda r: (r.get("data") or {}).get("average_confidence"),
            },
        ],
    },
    "language_translator": {
        "dynamic": _lt_io,
        "inputs": _LT_INPUTS,
        "outputs": _lt_fixed(),
    },
    "web_scraper": {
        "inputs": _WS_INPUTS,
        "outputs": _ws_outputs(),
    },
    "loop": {
        "inputs": [{"key": "items", "label": "Input Array", "state_key": "current_value"}],
        "outputs": [
            {"key": "output", "label": "Loop Output", "resolve": lambda r: r.get("current_value")},
            {"key": "count", "label": "Item Count", "resolve": _data_path("loop", "count")},
        ],
    },
    "audio_extractor": {"inputs": _AE_INPUTS, "outputs": _AE_OUTPUTS},
    "tesseract_ocr": {"inputs": _TO_INPUTS, "outputs": _TO_OUTPUTS},
}

_DEFAULT_IO: dict = {
    "inputs": [
        {"key": "value", "label": "Input Value", "state_key": "current_value"},
    ],
    "outputs": [
        {"key": "output", "label": "Node Output", "resolve": lambda r: r.get("current_value")},
    ],
}


def get_node_io(node_type: str | None, config: dict | None = None) -> dict:
    io = NODE_IO.get(node_type or "", _DEFAULT_IO)
    dynamic = io.get("dynamic")
    if dynamic is not None:
        try:
            return dynamic(config or {})
        except Exception:
            return io
    return io


def find_input(node_type: str | None, key: str, config: dict | None = None) -> dict | None:
    return next((i for i in get_node_io(node_type, config)["inputs"] if i["key"] == key), None)


def find_output(node_type: str | None, key: str, config: dict | None = None) -> dict | None:
    return next((o for o in get_node_io(node_type, config)["outputs"] if o["key"] == key), None)


def _public(io: dict) -> dict:
    return {
        "inputs":  [{"key": i["key"], "label": i["label"]} for i in io["inputs"]],
        "outputs": [{"key": o["key"], "label": o["label"]} for o in io["outputs"]],
    }


def public_node_io() -> dict:
    return {
        "nodes":   {t: _public(io) for t, io in NODE_IO.items()},
        "default": _public(_DEFAULT_IO),
        "dynamic": [t for t, io in NODE_IO.items() if io.get("dynamic")],
    }


def public_io_for(node_type: str | None, config: dict | None = None) -> dict:
    return _public(get_node_io(node_type, config))



def primary_value(node_type: str | None, result) -> object:
    """The node's primary output value (first declared output), used for display/history."""
    if not isinstance(result, dict):
        return None
    try:
        return get_node_io(node_type)["outputs"][0]["resolve"](result)
    except Exception:
        return None