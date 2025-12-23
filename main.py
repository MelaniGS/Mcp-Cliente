import logging 
from typing import List, Dict, Any
from contextlib import asynccontextmanager

import uvicorn
from fastapi import APIRouter, FastAPI, Body
from dotenv import load_dotenv

from app.models import MessageResponse
from app.services.service import get_respuesta, iniciar_mcp

# ---------------------------------------------------------------------
# CONFIGURACIÓN GLOBAL
# ---------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("main")

# ---------------------------------------------------------------------
# FASTAPI
# ---------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("--- INICIANDO APLICACIÓN ---")
    try:
        await iniciar_mcp()
        logger.info("--- APLICACIÓN INICIADA ---")
    except Exception as e:
        logger.exception(f"Error iniciando MCP: {e}")
    yield

app = FastAPI(
    title="LHIA-MCP Agent Service",
    root_path="/cliente-mcp",
    lifespan=lifespan,
)

router = APIRouter()

import json

@router.post("/message", response_model=MessageResponse, response_model_exclude_none=True)
async def recibir_message(request_payload: Dict[str, Any]):
    # LOG 1: Payload COMPLETO entrante
    try:
        logger.info("📦 Payload entrante:\n" + json.dumps(request_payload, indent=2, ensure_ascii=False))
    except Exception:
        logger.info(f"📦 Payload entrante (raw): {request_payload}")
    
    try:
        # Pasamos el diccionario directamente
        response = await get_respuesta(request_payload)
        return response
    except Exception as e:
        logger.error(f"Error al procesar el mensaje: {e}")
        # Return an error response
        return MessageResponse.create_response(
            status="error",
            messages_received=0,
            replies_count=0,
            timestamp=0,
            request_id="error",
            replies=[]
        )


app.include_router(router)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
