import os
import httpx
import logging
from fastapi import FastAPI, File, UploadFile, HTTPException, Query
from fastapi.responses import JSONResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("gateway")

app = FastAPI(title="OCR Gateway", version="1.0.0")

# Engine service URLs — resolved via Kubernetes DNS
ENGINE_URLS = {
    "tesseract": os.getenv("TESSERACT_URL", "http://engine-tesseract:8001"),
    "easyocr":   os.getenv("EASYOCR_URL",   "http://engine-easyocr:8002"),
    "paddle":    os.getenv("PADDLE_URL",     "http://engine-paddle:8003"),
}

TIMEOUT = httpx.Timeout(60.0)


@app.get("/healthz", tags=["health"])
def healthz():
    return {"status": "ok"}


@app.get("/engines", tags=["info"])
def list_engines():
    """Return the list of available OCR engines."""
    return {"engines": list(ENGINE_URLS.keys())}


@app.post("/ocr", tags=["ocr"])
async def run_ocr(
    file: UploadFile = File(...),
    engine: str = Query("tesseract", enum=["tesseract", "easyocr", "paddle"]),
    lang: str = Query("en", description="Language hint passed to the engine"),
):
    """
    Upload an image and route it to the requested OCR engine.

    - **file**: image file (PNG, JPEG, TIFF, BMP …)
    - **engine**: which OCR backend to use
    - **lang**: language code (e.g. `en`, `fr`, `ar`)
    """
    target = ENGINE_URLS.get(engine)
    if not target:
        raise HTTPException(status_code=400, detail=f"Unknown engine '{engine}'")

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Empty file")

    logger.info("Routing %s bytes -> %s (lang=%s)", len(image_bytes), engine, lang)

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                f"{target}/ocr",
                files={"file": (file.filename, image_bytes, file.content_type)},
                params={"lang": lang},
            )
        response.raise_for_status()
        return JSONResponse(content=response.json())

    except httpx.ConnectError:
        logger.error("Cannot reach engine %s at %s", engine, target)
        raise HTTPException(status_code=503, detail=f"Engine '{engine}' is unreachable")
    except httpx.HTTPStatusError as exc:
        logger.error("Engine %s returned %s", engine, exc.response.status_code)
        raise HTTPException(status_code=502, detail=f"Engine error: {exc.response.text}")
    except Exception as exc:
        logger.exception("Unexpected error forwarding to %s", engine)
        raise HTTPException(status_code=500, detail=str(exc))
