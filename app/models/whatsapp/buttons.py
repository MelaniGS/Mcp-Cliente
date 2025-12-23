from pydantic import BaseModel
from typing import List, Dict, Optional
from app.dtos.data import ProductDTO

class Reply(BaseModel):
    id: str
    title: str

class Button(BaseModel):
    type: str = "reply"
    reply: Reply

class InteractiveAction(BaseModel):
    buttons: List[Button]

class InteractiveBody(BaseModel):
    text: str

class InteractiveImage(BaseModel):
    link: str

class InteractiveHeader(BaseModel):
    type: str = "image"
    image: InteractiveImage

class InteractiveMessage(BaseModel):
    type: str = "button"
    header: Optional[InteractiveHeader] = None
    body: InteractiveBody
    action: InteractiveAction


class MessageButtonRequest(BaseModel):
    messaging_product: str = "whatsapp"
    recipient_type: str = "individual"
    to: str
    type: str = "interactive"
    interactive: InteractiveMessage

def create_button_request(
    to_whatsapp: str, 
    text_body: str, 
    button_rows: List[Dict[str, str]]
) -> MessageButtonRequest:
    
    if not (1 <= len(button_rows) <= 3):
         raise ValueError("El mensaje de botones requiere entre 1 y 3 botones.")
         
    list_of_buttons = []
    for row in button_rows:
        reply_dto = Reply(id=row['id'], title=row['title'])
        button_dto = Button(reply=reply_dto)
        list_of_buttons.append(button_dto)
        
    action_dto = InteractiveAction(buttons=list_of_buttons)
    body_dto = InteractiveBody(text=text_body)
    interactive_dto = InteractiveMessage(
        body=body_dto,
        action=action_dto
    )
    
    request_dto = MessageButtonRequest(
        to=to_whatsapp,
        interactive=interactive_dto
    )
    
    return request_dto

def create_product_message(
    to_whatsapp: str,
    product: ProductDTO
) -> MessageButtonRequest:
    """
    Crea un mensaje interactivo tipo 'Product Card' con imagen, precio y botón de agregar al carrito.
    """
    
    # 1. Configurar Header (Imagen)
    header_dto = None
    if product.image_url:
        header_dto = InteractiveHeader(
            image=InteractiveImage(link=product.image_url)
        )
    
    # 2. Configurar Body (Texto)
    # Formato solicitado:
    # Nombre del Producto
    # Oferta de Contado o Tarjeta: $100.00
    # https://link-producto.com
    # ¿Te interesa este producto?
    
    body_text = f"{product.name}\n\n"
    body_text += f"Oferta de Contado o Tarjeta: ${product.price:,.2f}\n"
    if product.product_url:
        body_text += f"{product.product_url}\n\n"
    else:
        body_text += "\n"
        
    body_text += "¿Te interesa este producto?"
    
    body_dto = InteractiveBody(text=body_text)
    
    # 3. Configurar Botón (Action)
    # ID formato: ADD_CART_{product_id}
    product_id = product.id if product.id else "000"
    
    reply_dto = Reply(
        id=f"ADD_CART_{product_id}",
        title="Añadir al carrito"
    )
    button_dto = Button(reply=reply_dto)
    action_dto = InteractiveAction(buttons=[button_dto])
    
    # 4. Ensamblar InteractiveMessage
    interactive_dto = InteractiveMessage(
        header=header_dto,
        body=body_dto,
        action=action_dto
    )
    
    # 5. Crear Request Final
    request_dto = MessageButtonRequest(
        to=to_whatsapp,
        interactive=interactive_dto
    )
    
    return request_dto
