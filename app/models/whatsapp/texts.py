from pydantic import BaseModel
from typing import Optional

class TextBody(BaseModel):
    body: str
    preview_url: Optional[bool] = False 

class MessageTextRequest(BaseModel):
    messaging_product: str = "whatsapp"
    recipient_type: str = "individual"
    to: str
    type: str = "text"
    text: TextBody

def create_text_request(
    to_whatsapp: str, 
    text_body: str
) -> MessageTextRequest:
    
    text_dto = TextBody(body=text_body)
    
    request_dto = MessageTextRequest(
        to=to_whatsapp,
        text=text_dto
    )
    
    return request_dto