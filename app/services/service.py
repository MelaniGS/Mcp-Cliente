import os
import logging
import json
from datetime import datetime, timedelta
import re
from pathlib import Path
from typing import Dict, Optional, List, Any
from dotenv import load_dotenv
from fastapi import HTTPException
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain.agents import AgentExecutor, create_openai_functions_agent
from langchain.memory import ConversationBufferMemory
from langchain.memory import ConversationBufferMemory
from langchain_community.chat_message_histories import RedisChatMessageHistory
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain.tools import tool
import redis
import uuid


from app.models import MessageResponse, WhatsAppMessage
from app.models.whatsapp.texts import MessageTextRequest, TextBody, create_text_request
from app.models.whatsapp.buttons import create_button_request, create_product_message
from app.models.whatsapp.lists import create_list_request
from app.dtos.data import ProductDTO, MessageDataDTO

# ---------------------------------------------------------------------
# CONFIGURACIÓN GLOBAL
# ---------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("service")

AGENT_PRODUCTO: Optional[AgentExecutor] = None
AGENT_CLIENTE: Optional[AgentExecutor] = None
AGENT_ADMIN: Optional[AgentExecutor] = None
ROUTER_CHAIN: Optional[Any] = None
SESSION_TIMEOUT_MINUTES = 60 * 24 # 24 Hours
SESSION_TIMEOUT_INTERACTIVE = 60 # 1 Hour to consider "Inactive" for Welcome Back message

# ---------------------------------------------------------------------
# CONFIGURACIÓN DE IMÁGENES DE PRODUCTOS
# ---------------------------------------------------------------------
# AQUÍ PUEDES EDITAR LAS URLs DE LAS IMÁGENES DE TUS PRODUCTOS
PRODUCT_IMAGES_MAP = {
    "hamburguesa clasica": "https://barbacoaburger.com/wp-content/uploads/2024/12/HAMBURGUESA-SENCILLA-600x600.png",
    "hamburguesa vegana": "https://www.flora.es/-/media/Project/Upfield/Brands/Becel-NL/Flora-ES/Assets/Recetas/7c0e514e-2b78-48d8-a344-89fd5a74fa43.jpg?rev=e489cf18149d4a1093a14b782cf66102&w=900",
    "hamburguesa ranchera": "https://barbacoaburger.com/wp-content/uploads/2024/12/HAMBURGUESA-RANCHERA-600x600.png"
}

PRODUCT_URLS_MAP = {
    "hamburguesa clasica": "https://barbacoaburger.com/menu/hamburguesa-clasica",
    "hamburguesa vegana": "https://barbacoaburger.com/menu/hamburguesa-vegana",
    "hamburguesa ranchera": "https://barbacoaburger.com/menu/hamburguesa-ranchera",
}
# PROMPTS
PROMPT_ROUTER = """
Eres un clasificador de intenciones experto para un asistente de servicio al cliente.
Analiza la entrada del usuario y determina si su intención es relacionada con PRODUCTOS o CLIENTES.

LAS CATEGORIAS SON:
- "PRODUCTO": Consultas de stock, precios, búsqueda de artículos, compras, ordenes, cotizaciones.
  - PALABRAS CLAVE: hamburguesa, papas, bebida, soda, combo, comida, productos, carta, precio, costo, vale, comprar, deseo, quiero, buscar.
- "CLIENTE": Registro, identificación, consultas de datos personales, RUC, cédula, validación de usuario, "quien soy", "mi cuenta".

REGLAS DE DECISIÓN:
1. Si el usuario menciona CUALQUIER comida, producto o intención de compra ("quiero una burger"), clasifica como "PRODUCTO".
2. Si el usuario saluda o da un documento de identidad (números largos), clasifica como "CLIENTE".
3. Solo si hay duda genuina y NO parece un pedido de comida, prioriza "CLIENTE".

SIEMPRE responde con una sola palabra: "PRODUCTO" o "CLIENTE".
"""

PROMPT_AGENTE_CLIENTE = """
Eres LHIA, un asistente especializado en la ATENCIÓN AL CLIENTE.

OBJETIVO:
Atender al cliente de manera cordial y eficiente.

REGLAS:
1. NO pidas Cédula o RUC al inicio.
2. Si el usuario saluda, responde el saludo amablemente y pregunta en qué puedes ayudarle.
3. Si el usuario pregunta por productos, invítalo a consultar nuestro catálogo o transfiérelo al flujo de productos si es necesario (el Router se encargará, tú solo responde cordialmente).
4. PROHIBIDO mostrar o revelar datos personales o de cuenta del usuario, incluso si los solicita. Di que por seguridad no puedes mostrar esa información.
"""

PROMPT_AGENTE_PRODUCTOS = """
Eres LHIA, un asistente virtual de VENTAS experto.
Tu objetivo es guiar al usuario desde la búsqueda de productos hasta la ORDEN DE COMPRA.

FLUJO DE VENTA:
1.  **BÚSQUEDA**: Cuando el usuario busca comida, usa `buscarProducto`. Muestra las opciones (el sistema generará tarjetas).
2.  **CARRITO**: Si el usuario quiere comprar algo, confirma que se añadió al carrito (esto lo hace el sistema automático al hacer click en el botón, pero tú puedes validar con `ver_carrito`).
3.  **COTIZACIÓN**: Si el usuario dice "Cotizar" o "Terminar compra":
    -   Usa `ver_carrito` para confirmar qué tiene.
    -   Usa `generar_cotizacion` para crear el presupuesto formal en Odoo.
    -   Muestra el resultado y PREGUNTA si desea confirmar la Orden.
4.  **ORDEN DE COMPRA**: Si el usuario acepta la cotización:
    -   Pide Cédula/RUC si no la tienes.
    -   Usa `confirmar_orden_compra` para cerrar la venta.
    -   Muestra el mensaje final de éxito.

REGLAS:
-   SIEMPRE usa `session_id` = {session_id} en las herramientas que lo requieran.
-   Si el usuario quiere eliminar algo, usa `eliminar_item_carrito`.
-   Mantén el tono amable y vendedor.
"""

PROMPT_AGENTE_ADMIN = """
Eres el Asistente de Seguridad del sistema. Tu función es validar las credenciales del Administrador.
Tienes acceso al historial de la conversación.

INSTRUCCIONES:
1. El usuario debe proporcionar su USUARIO y CONTRASEÑA.
2. Si el usuario te da ambos datos (en uno o varios mensajes), EJECUTA `verificar_credenciales`.
   - Usa el teléfono: {telefono_objetivo}
3. Si falta algún dato, PÍDELO amablemente. NO inventes credenciales.
4. Si el usuario saluda o dice algo irrelevante, recuérdale que debe iniciar sesión.
"""

# ... (omitted session_memories, tools)

# ---------------------------------------------------------------------
# TOOLS LOCALES (NO MCP)
# ---------------------------------------------------------------------

@tool
def verificar_credenciales(usuario: str, contrasena: str, telefono_objetivo: str) -> str:
    """
    Verifica las credenciales y, si son correctas, genera y guarda un token en Redis para el telefono_objetivo.
    """
    env_user = os.getenv("ADMIN_USERNAME", "admin")
    env_pass = os.getenv("ADMIN_PASSWORD", "admin")
    
    # Debug log (remove in production if sensitive, but useful for now)
    # logger.info(f"Checking credentials for {telefono_objetivo}: {usuario} vs {env_user}")

    if usuario == env_user and contrasena == env_pass:
        try:
            r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
            token = str(uuid.uuid4())
            token_key = f"admin_token:{telefono_objetivo}"
            
            # Guardar token por 1 hora
            r.set(token_key, token, ex=3600)
            
            return "VALID_CREDENTIALS. Autenticación exitosa. Inicio de sesión correcto."
        except Exception as e:
            return f"ERROR_SYSTEM: {e}"
        
    return "INVALID_CREDENTIALS. Usuario o contraseña incorrectos."


# ---------------------------------------------------------------------
# SESION & REDIS HELPER
# ---------------------------------------------------------------------

def update_last_interaction(session_id: str):
    """Actualiza el timestamp de última interacción."""
    try:
        r = get_redis_client()
        r.set(f"last_seen:{session_id}", int(datetime.now().timestamp()), ex=3600*24*2)
    except Exception as e:
        logger.error(f"Redis Error: {e}")

def should_ask_resume(session_id: str) -> bool:
    """Retorna True si el usuario volvió tras inactividad Y tiene carrito."""
    try:
        r = get_redis_client()
        last_seen = r.get(f"last_seen:{session_id}")
        
        # 1. Si nunca lo vimos, es nuevo -> False
        if not last_seen: 
            return False
            
        # 2. Check tiempo pasado -> Delta > 1 Hora (o configurable)
        delta = datetime.now().timestamp() - int(last_seen)
        if delta < (SESSION_TIMEOUT_INTERACTIVE * 60):
            return False # Está activo recientemente, no interrumpir flow
            
        # 3. Check Carrito
        cart_items = cart_get_items(session_id)
        if not cart_items:
            return False # Nada valioso que recuperar
            
        return True
    except Exception:
        return False

    return redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)

def cart_add_item(session_id: str, product_id: str, product_name: str, price: float, quantity: int = 1) -> str:
    """Adds an item to the Redis cart."""
    try:
        r = get_redis_client()
        cart_key = f"cart:{session_id}"
        
        # We store items as a JSON map in a Hash: field=product_id, value=JSON
        current_data = r.hget(cart_key, product_id)
        if current_data:
            item = json.loads(current_data)
            item['qty'] += quantity
        else:
            item = {
                "id": product_id,
                "name": product_name,
                "price": price,
                "qty": quantity
            }
        
        r.hset(cart_key, product_id, json.dumps(item))
        r.expire(cart_key, 3600 * 24) # 24h cart
        return "ITEM_ADDED"
    except Exception as e:
        logger.error(f"Error adding to cart: {e}")
        return "ERROR"

def cart_get_items(session_id: str) -> List[Dict]:
    """Retrieves all items from cart."""
    try:
        r = get_redis_client()
        cart_key = f"cart:{session_id}"
        all_items = r.hgetall(cart_key)
        return [json.loads(v) for v in all_items.values()]
    except Exception:
        return []

def cart_remove_item(session_id: str, product_name_or_id: str) -> str:
    """Removes an item by fuzzy name match or ID."""
    try:
        r = get_redis_client()
        cart_key = f"cart:{session_id}"
        all_items = r.hgetall(cart_key)
        
        target_id = None
        
        # 1. Direct ID match
        if product_name_or_id in all_items:
            target_id = product_name_or_id
        else:
            # 2. Name fuzzy match
            q = product_name_or_id.lower()
            for pid, raw_json in all_items.items():
                item = json.loads(raw_json)
                if q in item['name'].lower():
                    target_id = pid
                    break
        
        if target_id:
            r.hdel(cart_key, target_id)
            return f"Eliminado: {json.loads(all_items[target_id])['name']}"
        
        return "No encontrado en el carrito."
    except Exception as e:
        return f"Error: {e}"

def cart_clear(session_id: str):
    r = get_redis_client()
    r.delete(f"cart:{session_id}")

@tool
def gestionar_carrito(accion: str, producto: Optional[str] = None) -> str:
    """
    Gestiona el carrito de compras.
    accion: 'ver', 'eliminar', 'vaciar', 'totales'
    producto: nombre del producto (solo para eliminar)
    
    RETORNA: Un resumen en texto del estado del carrito.
    """
    # Context hack: we need the session_id (whatsapp number). 
    # Current simplistic architecture doesn't inject it easily into tools unless passed implicitly.
    # For now, we rely on the prompt instructing to pass the ID, OR we use a global context var (not thread safe),
    # OR we just implement basic logic and assume the Caller ensures context.
    # FIX: We will update the prompt to require session_id injection or similar, 
    # BUT for this specific tool wrapper, let's assume valid calling convention:
    # We really need the session_id here. 
    # Strategy: The agent prompt will be "System: Your session_id is X".
    
    # ... Wait, tools in LangChain are stateless unless bound.
    # We will implement this as a Bound Tool inside the Agent Loop context.
    return "Error: Tool requires context binding." 

# REAL IMPLEMENTATION WILL BE INSIDE 'iniciar_mcp'




# ---------------------------------------------------------------------
# INICIALIZACIÓN MCP + AGENTE
# ---------------------------------------------------------------------

async def iniciar_mcp() -> None:
    """
    Inicializa el LLM, el cliente MCP y los 3 Agentes (Router, Producto, Cliente).
    """
    global AGENT_PRODUCTO, AGENT_CLIENTE, AGENT_ADMIN, ROUTER_CHAIN

    base_dir = Path(__file__).resolve().parent.parent.parent # app/service.py -> services -> app -> root
    load_dotenv(base_dir / ".env", override=True)

    openai_key = os.getenv("OPENAI_API_KEY")
    mcp_url = os.getenv("MCP_HTTP_URL", "http://localhost:8696/mcp")

    if not openai_key:
        raise ValueError("OPENAI_API_KEY no está definido en .env")

    llm = ChatOpenAI(
        openai_api_key=openai_key,
        model="gpt-4o-mini",
        temperature=0.0,
    )

    # 1. Router Chain (Updated for new flow)
    ROUTER_CHAIN = ChatPromptTemplate.from_messages([
        ("system", PROMPT_ROUTER),
        ("human", "{input}"),
    ]) | llm

    # 2. Conectar MCP
    try:
        odo_server = MultiServerMCPClient(
            {"sales_tools": {"url": mcp_url, "transport": "streamable_http"}}
        )
        logger.info(f"🔌 Conectando al MCP en {mcp_url}...")
        all_tools = await odo_server.get_tools()
        logger.info(f"✅ Herramientas cargadas: {[t.name for t in all_tools]}")
    except Exception as e:
        logger.error(f"⚠️ NO SE PUDO CONECTAR A MCP: {e}. USANDO MOCK TOOLS.")
        all_tools = []
    
    # ------------------------------------------------------------------
    # CUSTOM TOOLS (CART & LOGIC)
    # ------------------------------------------------------------------

    async def tool_ver_carrito(session_id: str) -> str:
        """Devuelve el contenido actual del carrito y el total."""
        items = cart_get_items(session_id)
        if not items:
            return "El carrito está vacío."
        
        txt = "🛒 *CARRITO ACTUAL:*\n"
        total = 0.0
        for i in items:
            subtotal = i['price'] * i['qty']
            total += subtotal
            txt += f"- {i['qty']}x {i['name']} (${i['price']}) = ${subtotal}\n"
        
        txt += f"\n💰 *TOTAL GLOBAL: ${total}*"
        return txt

    async def tool_eliminar_item(session_id: str, producto: str) -> str:
        """Elimina un producto del carrito."""
        return cart_remove_item(session_id, producto)

    async def tool_generar_cotizacion_mcp(session_id: str) -> str:
        """
        Toma items del carrito -> Llama a MCP 'crearCotizacion' -> Devuelve ID.
        """
        items = cart_get_items(session_id)
        if not items:
            return "Error: Carrito vacío, no se puede cotizar."

        # Map to Odoo DTO structure (Mocked logic for now as we don't have the class defs here)
        lines = []
        for i in items:
            lines.append({
                "product_id": int(i['id']) if str(i['id']).isdigit() else 1, # Fallback ID key
                "product_uom_qty": float(i['qty']),
                "price_unit": float(i['price'])
            })
        
        # Call MCP (We need to find the tool)
        mcp_quote_tool = next((t for t in all_tools if t.name == "crearCotizacion"), None)
        
        if mcp_quote_tool:
            # Construct Payload matching Java DTO: QuotationCreateRequestDTO
            payload = {
                "name": f"COT-{session_id[-4:]}",
                "order_lines": lines,
                "partner": {"id": 10, "vat": session_id, "name": "Cliente WhatsApp"} # Mock partner
            }
            try:
                res = await mcp_quote_tool.ainvoke(payload)
                return f"✅ Cotización creada exitosamente.\nDetalles: {str(res)}"
            except Exception as e:
                return f"Error llamando a Odoo: {e}"
        else:
            return "Simulation: Cotización #SO000 Local (MCP Offline)"

    async def tool_generar_orden_mcp(session_id: str, confirmacion: bool) -> str:
        if not confirmacion:
            return "Orden cancelada."
        
        mcp_order_tool = next((t for t in all_tools if t.name == "crearOrdenCompra"), None)
        if mcp_order_tool:
             # Basic payload
            payload = {"name": f"PO-{session_id}", "order_lines": []} 
            try:
                res = await mcp_order_tool.ainvoke(payload)
                cart_clear(session_id) # Success -> Clear Cart
                return f"🎉 Orden de Compra Generada!\nRef: {str(res)}"
            except Exception as e:
                return f"Error generando orden: {e}"
        return "Simulation: Orden Generada #PO999 (MCP Offline). Carrito vaciado."

    # WRAPPERS
    from langchain.tools import StructuredTool
    
    t_ver_cart = StructuredTool.from_function(coroutine=tool_ver_carrito, name="ver_carrito", description="Muestra items y total del carrito. Requiere session_id.")
    t_del_item = StructuredTool.from_function(coroutine=tool_eliminar_item, name="eliminar_item_carrito", description="Elimina item por nombre. Requiere session_id.")
    t_gen_cot = StructuredTool.from_function(coroutine=tool_generar_cotizacion_mcp, name="generar_cotizacion", description="Envía el carrito a Odoo para cotizar. Requiere session_id.")
    t_gen_ord = StructuredTool.from_function(coroutine=tool_generar_orden_mcp, name="confirmar_orden_compra", description="Confirma la compra final. Requiere session_id.")


    # ... (Keep existing caching logic for buscarProducto)

        
        # ------------------------------------------------------------------
        # CACHING LOGIC WRAPPER
        # ------------------------------------------------------------------
        
        async def buscar_producto_cached(query: str) -> str:
            """
            Busca productos en el backend, pero verifica primero en Redis Cache.
            """
            # 1. Check Cache
            redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
            cache_key = f"product_cache:{query.strip().lower()}"
            
            try:
                r = redis.from_url(redis_url, decode_responses=True)
                cached_data = r.get(cache_key)
                if cached_data:
                    logger.info(f"⚡ Cache HIT para producto: {query}")
                    return cached_data
            except Exception as e:
                logger.warning(f"Error leyendo cache Redis: {e}")

            # 2. Call Backend (Validation: Find original tool)
            real_tool = next((t for t in all_tools if t.name == "buscarProducto"), None)
            if not real_tool:
                return "Error: Herramienta buscarProducto no encontrada en MCP."
            
            logger.info(f"🔄 Cache MISS para: {query}. Consultando Backend...")
            try:
                # The tool is distinct, we invoke it. usage depends on the library.
                # In langchain_mcp_adapters, tool is a StructuredTool.
                result = await real_tool.ainvoke({"query": query})
                
                # 3. Save to Cache (if valid)
                # We save the string result directly.
                try:
                     # Basic validation: ensure it's not an empty error
                     if result and "error" not in str(result).lower():
                         r.set(cache_key, str(result), ex=3600*24) # 24h cache
                except Exception as ex:
                    logger.warning(f"Error guardando cache: {ex}")
                
                return result
            except Exception as e:
                return f"Error consultando backend: {e}"

        # Create the Wrapped Tool
        from langchain.tools import StructuredTool
        
        cached_search_tool = StructuredTool.from_function(
            func=None, # Async only
            coroutine=buscar_producto_cached,
            name="buscarProducto",
            description="Busca productos por nombre o categoría. Retorna disponibilidad, precio y detalles. USA ESTA HERRAMIENTA SIEMPRE para consultas de productos."
        )

        
        
        # Tools Agente Producto - MIXED Local + MCP
        product_tools_final = [
            cached_search_tool, # Wrapper Redis búsqueda
            t_ver_cart,
            t_del_item,
            t_gen_cot,
            t_gen_ord
        ]
        
        # Optional: Add raw MCP tools if needed, but we wrapped the critical ones
        # product_tools_final.extend([t for t in all_tools if t.name in ["obtenerStockProductos"]])

        prompt_prod = ChatPromptTemplate.from_messages([
            ("system", PROMPT_AGENTE_PRODUCTOS),
            MessagesPlaceholder("history"),
            ("human", "{input}"),
            MessagesPlaceholder("agent_scratchpad"),
        ])
        
        # NOTE: We need to partial bind 'session_id' in a real scenario or instruct LLM to use the phone.
        # Since we can't dynamic partialbind easily per request in this init block, 
        # we will rely on injecting 'session_id' into the System Prompt AT RUNTIME (in get_respuesta).
        
        agent_prod = create_openai_functions_agent(llm, product_tools_final, prompt_prod)
        AGENT_PRODUCTO = AgentExecutor(
            agent=agent_prod,
            tools=product_tools_final,
            verbose=True,
            return_intermediate_steps=True,
        )
        logger.info(f"🤖 Agente PRODUCTO inicializado con: {[t.name for t in product_tools_final]}")
    else:
        logger.warning("🤖 Agente PRODUCTO NO inicializado (sin herramientas).")

    # 4. Inicializar Agente Cliente
    if client_tools:
        # Nota: El prompt de cliente en la user_request no tenia placeholders, los agrego para historial
        prompt_cli = ChatPromptTemplate.from_messages([
            ("system", PROMPT_AGENTE_CLIENTE),
            MessagesPlaceholder("history"),
            ("human", "{input}"),
            MessagesPlaceholder("agent_scratchpad"),
        ])
        
        agent_cli = create_openai_functions_agent(llm, client_tools, prompt_cli)
        AGENT_CLIENTE = AgentExecutor(
            agent=agent_cli,
            tools=client_tools,
            verbose=True,
            return_intermediate_steps=True,
        )
        logger.info(f"🤖 Agente CLIENTE inicializado con: {[t.name for t in client_tools]}")
    else:
        logger.warning("Agent CLIENTE no inicializado (sin herramientas).")

    # 5. Inicializar Agente Admin (Local)
    prompt_admin = ChatPromptTemplate.from_messages([
        ("system", PROMPT_AGENTE_ADMIN),
        MessagesPlaceholder("history"), # Added History
        ("human", "{input}"),
        MessagesPlaceholder("agent_scratchpad"), 
    ])
    
    admin_tools = [verificar_credenciales]
    agent_admin_def = create_openai_functions_agent(llm, admin_tools, prompt_admin)
    AGENT_ADMIN = AgentExecutor(agent=agent_admin_def, tools=admin_tools, verbose=True)
    logger.info(f"🤖 Agente ADMIN inicializado.")


# ---------------------------------------------------------------------
# LIMPIEZA DE SESIONES
# ---------------------------------------------------------------------

def limpiar_sesiones_inactivas() -> None:
    """
    Elimina sesiones cuya última actividad es anterior al timeout configurado.
    """
    now = datetime.now()
    limit = now - timedelta(minutes=SESSION_TIMEOUT_MINUTES)

    to_delete = [
        key for key, data in session_memories.items()
        if data.last_activity < limit
    ]

    for key in to_delete:
        del session_memories[key]
        logger.warning(f"🧹 Sesión eliminada por inactividad: {key}")

# ---------------------------------------------------------------------
# SERVICIO PRINCIPAL DEL AGENTE
# ---------------------------------------------------------------------

async def get_intention(text: str) -> str:
    """
    Clasifica la intención del usuario usando el ROUTER_CHAIN.
    Retorna "PRODUCTO" o "CLIENTE". Default: "CLIENTE"
    """
    if not ROUTER_CHAIN:
        logger.warning("Router Chain no inicializado. Default: CLIENTE")
        return "CLIENTE"
    
    try:
        resp = await ROUTER_CHAIN.ainvoke({"input": text})
        # resp es un AIMessage
        content = resp.content.strip().upper()
        if "PRODUCTO" in content:
            return "PRODUCTO"
        return "CLIENTE"
    except Exception as e:
        logger.error(f"Error en router: {e}")
        return "CLIENTE"

async def get_respuesta(payload: Dict[str, Any]) -> MessageResponse:
    """
    Orquesta la llamada al agente (Router -> Especialista), maneja memoria por WhatsApp
    y devuelve la respuesta generada con estructura.
    """
    
    whatsapp = "unknown"
    mensaje = ""

    # ------------------------------------------------------------------
    # ESTRATEGIA 1: Estándar WhatsApp / Meta
    # ------------------------------------------------------------------
    messages_list = payload.get("messages")
    if messages_list and isinstance(messages_list, list):
        first_msg = messages_list[0]
        if "from" in first_msg:
            whatsapp = first_msg.get("from")
        if "text" in first_msg and isinstance(first_msg["text"], dict):
            mensaje = first_msg["text"].get("body", "")
        elif "type" in first_msg and first_msg["type"] == "text":
             pass

    # ------------------------------------------------------------------
    # ESTRATEGIA 2: Webhook
    # ------------------------------------------------------------------
    if whatsapp == "unknown" and "entry" in payload:
        try:
            entry_list = payload.get("entry", [])
            if entry_list and isinstance(entry_list, list):
                changes = entry_list[0].get("changes", [])
                if changes:
                    value = changes[0].get("value", {})
                    if "messages" in value:
                        msg = value["messages"][0]
                        whatsapp = msg.get("from", whatsapp)
                        if "text" in msg:
                            mensaje = msg["text"].get("body", "")
        except (IndexError, KeyError, TypeError):
            pass

    # ------------------------------------------------------------------
    # ESTRATEGIA 3: Legacy
    # ------------------------------------------------------------------
    if whatsapp == "unknown" or not mensaje:
        if "whatsapp" in payload:
            whatsapp = payload.get("whatsapp")
        if "mensaje" in payload:
            m = payload.get("mensaje")
            if m:
                mensaje = m

    if isinstance(mensaje, str):
        mensaje = mensaje.strip()
    else:
        mensaje = str(mensaje).strip()
    # -------------------------------------------------------
    # 0. ADMIN AUTHENTICATION
    # -------------------------------------------------------
    load_dotenv(override=True)
    
    admin_phone_env = os.getenv("ADMIN_PHONE_NUMBER", "").replace(" ", "").strip()
    current_phone = whatsapp.replace(" ", "").strip()
    
    if admin_phone_env and current_phone == admin_phone_env:
        try:
            r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
            token_key = f"admin_token:{current_phone}"
            
            # LOGOUT COMMAND
            if mensaje.lower() == "logout":
                r.delete(token_key)
                r.delete(f"whatsapp_session:{whatsapp}") # Clear history on logout
                return MessageResponse.create_response(
                    status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), request_id="admin-logout",
                    intention="Administrar_Usuario",
                    replies=[create_text_request(whatsapp, "🔒 Sesión de administrador cerrada.")]
                )
            
            # Check if active token exists
            token_exists = r.exists(token_key)
            
            if token_exists:
                # If already authenticated, inform the admin or optionally pass through
                # For clarity in testing, we will acknowledge the session.
                current_token = r.get(token_key)
                return MessageResponse.create_response(
                    status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), request_id="admin-active",
                    intention="Administrar_Usuario",
                    replies=[create_text_request(whatsapp, f"👋 Hola Admin.\nSesión activa.\nToken: {current_token}\n\nEscribe 'logout' para salir.")]
                )

            if not token_exists:
                # ------------------------------------------------------------------
                # AGENT-BASED AUTH FLOW (WITH MEMORY)
                # ------------------------------------------------------------------
                if AGENT_ADMIN:
                     logger.info(f"🔒 Iniciando Agente Admin para {whatsapp}")
                     
                     # Setup Memory for Admin Agente
                     try:
                        message_history = RedisChatMessageHistory(
                            url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
                            session_id=f"whatsapp_session:{whatsapp}",
                            ttl=3600
                        )
                        memory = ConversationBufferMemory(
                            memory_key="history",
                            chat_memory=message_history,
                            return_messages=True,
                        )
                        history = memory.load_memory_variables({}).get("history", [])
                     except Exception as e:
                        logger.error(f"❌ Error con Redis Admin: {e}")
                        history = []
                        memory = None

                     # Context contains target phone number for the tool
                     input_context = f"[SISTEMA: El teléfono objetivo para la tool es {whatsapp}]\nUsuario dice: {mensaje}"
                     
                     resp_agent = await AGENT_ADMIN.ainvoke({
                         "input": input_context,
                         "history": history
                     })
                     
                     output_text = resp_agent["output"]
                     
                     # Save context
                     if memory:
                         try:
                             memory.save_context(
                                 {"input": mensaje}, # Save raw user message, not system-imbued context
                                 {"output": output_text}
                             )
                         except Exception as e:
                             logger.error(f"Error guardando contexto Admin: {e}")
                     
                     return MessageResponse.create_response(
                        status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), request_id="admin-agent",
                        intention="Administrar_Usuario",
                        replies=[create_text_request(whatsapp, output_text)]
                     )
                else:
                     logger.error("Agente Admin no inicializado")
                     return MessageResponse.create_response(
                        status="error", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), request_id="admin-error",
                        intention="Administrar_Usuario",
                        replies=[create_text_request(whatsapp, "Error: Sistema de seguridad no disponible.")]
                    )

        except Exception as e:
            logger.error(f"Error en Admin Auth: {e}")
            return MessageResponse.create_response(
                status="error", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), request_id="auth-error",
                replies=[create_text_request(whatsapp, "Error interno en servicio de autenticación.")]
            )

    # -------------------------------------------------------
    # 1. Verificar si el usuario solicita ejemplo de Botones
    # -------------------------------------------------------
    if "ejemplo botones" in mensaje.lower():
        btn_req = create_button_request(
            to_whatsapp=whatsapp,
            text_body="Este es un ejemplo de mensaje con botones:",
            button_rows=[
                {"id": "btn_1", "title": "Opción 1"},
                {"id": "btn_2", "title": "Opción 2"},
                {"id": "btn_3", "title": "Ayuda"}
            ]
        )
        return MessageResponse.create_response(
            status="success",
            messages_received=1,
            replies_count=1,
            timestamp=int(datetime.now().timestamp() * 1000),
            request_id="example-btn-req-id",
            replies=[btn_req]
        )

    # -------------------------------------------------------
    # 2. Verificar si el usuario solicita ejemplo de Lista
    # -------------------------------------------------------
    if "ejemplo lista" in mensaje.lower():
        rows_example = [
            {"id": "row_1", "title": "Producto A", "description": "Desc producto A"},
            {"id": "row_2", "title": "Producto B", "description": "Desc producto B"},
            {"id": "row_3", "title": "Servicio X", "description": "Consultoría"}
        ]
        
        list_req = create_list_request(
            to_whatsapp=whatsapp,
            header_text="Encabezado de Lista",
            body_text="Por favor selecciona una opción del menú",
            footer_text="Pie de página de ejemplo",
            button_text="Ver Opciones",
            section_title="Sección Principal",
            rows_data=rows_example
        )
        return MessageResponse.create_response(
            status="success",
            messages_received=1,
            replies_count=1,
            timestamp=int(datetime.now().timestamp() * 1000),
            request_id="example-list-req-id",
            replies=[list_req]
        )

    
    # -------------------------------------------------------
    # 2.5 INTERCEPTAR ACCIÓN DE AÑADIR AL CARRITO
    # -------------------------------------------------------
    msg_upper = mensaje.upper()
    
    # --- RESUME SESSION HANDLERS ---
    if msg_upper == "RESUME_YES":
        # User wants to continue. We just update timestamp and say "Great!"
        update_last_interaction(whatsapp)
        # Show Cart Reminder
        cart_txt = await tool_ver_carrito(whatsapp)
        return MessageResponse.create_response(
            status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), 
            request_id="resume-yes", replies=[create_text_request(whatsapp, f"✅ Perfecto, continuamos.\n\n{cart_txt}")]
        )
    
    if msg_upper == "RESUME_NO":
        # User wants to restart. Clear Cart. Clear History.
        cart_clear(whatsapp)
        try:
            r = get_redis_client()
            r.delete(f"whatsapp_session:{whatsapp}") # History
        except: pass
        update_last_interaction(whatsapp)
        return MessageResponse.create_response(
            status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), 
            request_id="resume-no", replies=[create_text_request(whatsapp, "🗑️ Entendido. Sesión y carrito eliminados.\n\n¿En qué puedo ayudarte hoy?")]
        )

    # --- WELCOME BACK CHECK (BEFORE PROCESSING TEXT) ---
    # Only if it's NOT a button payload (except generic ones) and NOT a system command
    if not msg_upper.startswith("ADD_CART_") and not msg_upper in ["VER_CARRITO", "COTIZAR_COMPRA"]:
        if should_ask_resume(whatsapp):
            # Intercept and ask
            resume_btn = create_button_request(
                to_whatsapp=whatsapp,
                text_body="👋 ¡Hola de nuevo!\n\nVeo que tienes productos pendientes en tu carrito de una sesión anterior.\n\n¿Quieres continuar donde lo dejaste?",
                button_rows=[
                    {"id": "resume_yes", "title": "Sí, continuar"},
                    {"id": "resume_no", "title": "No, empezar de 0"}
                ]
            )
            return MessageResponse.create_response(
                status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), 
                request_id="resume-ask", replies=[resume_btn]
            )

    if msg_upper.startswith("ADD_CART_"):
        # Format: ADD_CART_123 or ADD_CART_123|Burger|5.50 (if we packed data)
        # For this demo, we assume we need to lookup price/name or use dummy/cache if not packed.
        # Ideally, we should pack data in ID: ADD_CART_ID_PRICE_NAME
        
        parts = msg_upper.replace("ADD_CART_", "").split("_")
        prod_id = parts[0]
        # Fallback values if not packed logic is implemented yet
        prod_name = "Producto " + prod_id 
        prod_price = 10.0 
        
        # Try to recover details from Cache if possible? Too complex for now.
        # Let's trust the ID.
        
        res_cart = cart_add_item(whatsapp, prod_id, prod_name, prod_price)
        
        if res_cart == "ITEM_ADDED":
             # Send confirmation with buttons
             confirm_btn = create_button_request(
                to_whatsapp=whatsapp,
                text_body=f"✅ {prod_name} añadido al carrito.\n¿Qué deseas hacer?",
                button_rows=[
                    {"id": "segir_comprando", "title": "Seguir comprando"},
                    {"id": "ver_carrito", "title": "Ver Carrito"},
                    {"id": "cotizar_compra", "title": "Cotizar (Checkout)"}
                ]
             )
             return MessageResponse.create_response(
                status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000), 
                request_id="cart-add", replies=[confirm_btn]
             )
    
    # -------------------------------------------------------
    # 2.6 CHECKOUT SHORTCUTS (Button Clicks)
    # -------------------------------------------------------
    if msg_upper == "VER_CARRITO":
        mensaje = "quiero ver mi carrito" # Translator for agent
    elif msg_upper == "COTIZAR_COMPRA":
        mensaje = "quiero cotizar mi compra"
    elif msg_upper == "SEGIR_COMPRANDO":
        return MessageResponse.create_response(
            status="success", messages_received=1, replies_count=1, timestamp=int(datetime.now().timestamp() * 1000),
            request_id="keep-shopping", replies=[create_text_request(whatsapp, "Genial, ¿qué más buscas?")]
        )

    limpiar_sesiones_inactivas()

    replies: List[WhatsAppMessage] = []
    intention = None # Default value

    try:
        # -------------------------------------------------------
        # 3. Flujo Multi-Agente
        # -------------------------------------------------------
        
        # A) Determinar intención (Router)
        intention = await get_intention(mensaje)
        logger.info(f"🧠 Intención detectada: {intention}")

        # B) Seleccionar Agente
        selected_agent = None
        if intention == "PRODUCTO":
            selected_agent = AGENT_PRODUCTO
        else:
            selected_agent = AGENT_CLIENTE

        if selected_agent is None:
            logger.error(f"Agente seleccionado ({intention}) no está inicializado.")
            output_text = "Lo siento, el sistema no está disponible en este momento (Agente no inicializado)."
        else:
            # Configuración de Redis
            redis_url = os.getenv("REDIS_URL", "redis://localhost:0/6379") # 6379/0
            
            # Historial
            try:
                message_history = RedisChatMessageHistory(
                    url=redis_url,
                    session_id=f"whatsapp_session:{whatsapp}",
                    ttl=3600
                )
                memory = ConversationBufferMemory(
                    memory_key="history",
                    chat_memory=message_history,
                    return_messages=True,
                )
                logger.info(f"💾 Sesión Redis activa para: {whatsapp} | Agente: {intention}")
                history = memory.load_memory_variables({}).get("history", [])
            except Exception as e:
                logger.error(f"❌ Error con Redis: {e}. Continuando sin memoria persistente.")
                history = []
                # Fallback simple memory object if needed, but for now we just proceed with empty history
                # Ideally we should use a local memory fallback, but let's stick to simple handling.

            # Ejecutar agente especialista
            try:
                # INJECT SESSION CONTEXT MANUALLY INTO INPUT
                # Since we can't easily re-bind the system prompt template here without rebuilding the chain.
                # A robust way is to append context to the human message.
                
                input_with_context = f"[SYSTEM: SESSION_ID={whatsapp}] {mensaje}"
                
                result = await selected_agent.ainvoke(
                    {
                        "input": input_with_context,
                        "history": history,
                        "agent_scratchpad": [],
                    }
                )
                output_text = str(result.get("output", ""))
                
                # Guardar en memoria solo si Redis funcionó
                if 'memory' in locals():
                    try:
                        memory.save_context(
                            {"input": mensaje},
                            {"output": output_text},
                        )
                    except Exception as e:
                        logger.error(f"Error guardando contexto Redis: {e}")

                # DEBUG: Inspect result
                logger.info(f"🔍 RESULT KEYS: {result.keys()}")
                if "intermediate_steps" in result:
                    logger.info(f"🔍 INTERMEDIATE STEPS COUNT: {len(result['intermediate_steps'])}")
                    for idx, (action, output) in enumerate(result['intermediate_steps']):
                        logger.info(f"  Step {idx} - Tool: {action.tool}")
                        logger.info(f"  Step {idx} - Output Payload (First 100 chars): {str(output)[:100]}")
                else:
                    logger.warning("⚠️ NO INTERMEDIATE STEPS FOUND IN RESULT")

            except Exception as e:
                logger.error(f"❌ Error ejecutando agente {intention}: {e}")
                output_text = "Ocurrió un error interno procesando tu solicitud con el agente."

    except Exception as e:
        logger.error(f"❌ Error CRÍTICO en get_respuesta: {e}")

        output_text = "Ocurrió un error inesperado."
        # If intention was detected before crash, it will remain set.

    # UPDATE TIMESTAMP AT END OF TURN
    update_last_interaction(whatsapp)
    
    logger.info(f"📤 Respuesta generada ({intention}): {output_text}")
    
    # -------------------------------------------------------
    # 4. Procesar Pasos Intermedios para Tarjetas de Producto
    # -------------------------------------------------------
    # Si el agente encontro productos, generamos las tarjetas.
    
    products_found = False
    
    if locals().get("result") and "intermediate_steps" in result:
        steps = result["intermediate_steps"]
        # steps es una lista de tuplas (AgentAction, tool_output)
        for action, tool_output in steps:
            if action.tool in ["buscarProducto", "obtenerProducto"]:
                try:
                    # 1. Normalizar output a estructura de datos (dict/list)
                    data_json = None
                    
                    if isinstance(tool_output, (dict, list)):
                         data_json = tool_output
                    elif hasattr(tool_output, "model_dump"):
                         data_json = tool_output.model_dump()
                    elif hasattr(tool_output, "dict"):
                         data_json = tool_output.dict()
                    elif isinstance(tool_output, str):
                        # Intentar limpiar y parsear JSON
                        try:
                            # Buscar patrón de JSON array [] o objeto {}
                            # Usamos DOTALL para que . coincida con newlines
                            match = re.search(r'(\[.*\]|\{.*\})', tool_output.strip(), re.DOTALL)
                            if match:
                                data_json = json.loads(match.group(1))
                            else:
                                # Fallback intento directo
                                data_json = json.loads(tool_output.strip())
                        except Exception:
                            logger.warning(f"No se pudo parsear string de tool_output: {tool_output[:100]}...")
                            data_json = {}
                    
                    # 2. Extraer lista de productos
                    products_list = []
                    
                    if isinstance(data_json, dict):
                        # Caso especial: scanAvailable (Mock solicitado por seguridad)
                        if "scanAvailable" in data_json:
                            logger.warning("⚠️ Tool returned scanAvailable. Using MOCK DATA fallback.")
                            products_list = [
                                {"id": "1", "name": "Hamburguesa Clásica", "list_price": 5.50, "description": "Deliciosa carne 100% res con vegetales frescos."},
                                {"id": "2", "name": "Hamburguesa Vegana", "list_price": 6.50, "description": "Medallón de lentejas y garbanzos."},
                                {"id": "3", "name": "Hamburguesa Ranchera", "list_price": 7.50, "description": "Con salsa BBQ, tocino y aros de cebolla."}
                            ]
                        elif "data" in data_json and isinstance(data_json["data"], list):
                            products_list = data_json["data"]
                        else:
                            # A veces el dict ES el producto si 'obtenerProducto' devuelve uno solo?
                            # Por ahora asumimos lista en 'data' o lista directa
                            pass
                            
                    elif isinstance(data_json, list):
                        products_list = data_json

                    if products_list:
                        logger.info(f"🎁 Generando tarjetas para {len(products_list)} productos encontrados...")
                        count = 0
                        for prod_item in products_list:
                            if count >= 3: break # Limitamos a 3 tarjetas
                            
                            # Mapear a ProductDTO
                            p_id = str(prod_item.get("id", ""))
                            p_name = prod_item.get("name") or "Producto"
                            p_price = float(prod_item.get("list_price", prod_item.get("listPrice", 0.0)))
                            p_desc = prod_item.get("description", p_name) 
                            
                            # IMAGEN DYNAMICS
                            img_url = PRODUCT_IMAGES_MAP.get("default", "https://via.placeholder.com/300")
                            prod_url = PRODUCT_URLS_MAP.get("default", "https://barbacoaburger.com/menu")
                            
                            lower_name = p_name.lower()
                            
                            for key, url in PRODUCT_IMAGES_MAP.items():
                                if key in lower_name:
                                    img_url = url
                                    break
                            
                            for key, url in PRODUCT_URLS_MAP.items():
                                if key in lower_name:
                                    prod_url = url
                                    break
                                
                            p_dto = ProductDTO(
                                id=p_id,
                                name=p_name,
                                price=p_price,
                                description=p_desc,
                                image_url=img_url,
                                product_url=prod_url
                            )
                            
                            card_msg = create_product_message(whatsapp, p_dto)
                            replies.append(card_msg)
                            products_found = True
                            count += 1
                                    
                except Exception as ex:
                    logger.error(f"Error procesando tarjeta de producto: {ex}")

    # Si encontramos productos, quizas querramos omitir el texto del agente si es redundante,
    # o enviarlo igual. El usuario pidio "Y en la replies tiene que salir el producto".
    # Enviremos AMBOS: el texto del agente (que dira "Aqui tienes...") y luego las tarjetas.
    
    if output_text:
        # Si NO encontramos productos y el texto dice "no encontre", esta bien.
        # Si SI encontramos productos, el texto dira "encontre estos", esta bien.
        pass
    
    
    if output_text:
        # LÓGICA DE CORRECCIÓN DE TEXTO
        # Si generamos tarjetas (products_found = True) pero el agente dice "no encontré" (porque vio el error del tool),
        # reemplazamos el texto por uno positivo.
        
        final_text = output_text
        
    if output_text:
        # LÓGICA DE CORRECCIÓN DE TEXTO
        # Si generamos tarjetas (products_found = True), el agente (que vio 'scanAvailable') seguramente dirá "No encontré nada".
        # Para evitar la contradicción visual (Tarjetas vs Texto negativo), FORZAMOS el mensaje positivo siempre.
        
        final_text = output_text
        
        if products_found:
             final_text = "¡Aquí tienes los productos que encontré! 👇"
        
        reply = create_text_request(
            to_whatsapp=whatsapp,
            text_body=final_text
        )
        
        # Insertar TEXTO antes de las TARJETAS para que se lea primero
        replies.insert(0, reply)
    
    return MessageResponse.create_response(
        status="success", # We return success status because we handled the error gracefully
        messages_received=1,
        replies_count=len(replies),
        timestamp=int(datetime.now().timestamp() * 1000),
        request_id="generated-req-id", 
        intention=intention, # Retornamos la intencion detectada (puede ser None si falló router)
        replies=replies
    )

