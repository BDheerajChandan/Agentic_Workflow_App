# app/nodes/start.py

def start_node(state, config):
    value = state.get("input")
    files = state.get("files") or []

    assets = []
    for a in state.get("audio_assets") or (config or {}).get("audio_assets") or []:
        if not isinstance(a, dict):
            continue
        aid = a.get("asset_id") or a.get("id")
        if aid:
            assets.append({
                "asset_id": aid,
                "filename": a.get("filename"),
                "size_bytes": a.get("size_bytes"),
            })

    return {
        "current_value": value,
        "files": files,
        "audio_assets": assets,
        "audio_asset_id": assets[0]["asset_id"] if assets else None,
        "data": {
            **state.get("data", {}),
            "start": value,
            "start_files": files,
            "start_audio_assets": assets,
        },
    }