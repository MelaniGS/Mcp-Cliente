from pydantic import BaseModel
from typing import Optional

class ImageContent(BaseModel):
    id: Optional[str] = None
    link: Optional[str] = None
    caption: Optional[str] = None

class MessageImageRequest(BaseModel):
    messaging_product: str = "whatsapp"
    recipient_type: str = "individual"
    to: str
    type: str = "image"
    image: ImageContent

def create_image_request(
    to_whatsapp: str, 
    image_id: Optional[str] = None,
    image_link: Optional[str] = None,
    caption: Optional[str] = None
) -> MessageImageRequest:
    
    image_dto = ImageContent(id=image_id, link=image_link, caption=caption)
    
    request_dto = MessageImageRequest(
        to=to_whatsapp,
        image=image_dto
    )
    
    return request_dto