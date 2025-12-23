from pydantic import BaseModel

class StickerContent(BaseModel):
    id: str

class MessageStickerRequest(BaseModel):
    messaging_product: str = "whatsapp"
    recipient_type: str = "individual"
    to: str
    type: str = "sticker"
    sticker: StickerContent

def create_sticker_request(
    to_whatsapp: str, 
    sticker_id: str
) -> MessageStickerRequest:
    
    sticker_dto = StickerContent(id=sticker_id)
    
    request_dto = MessageStickerRequest(
        to=to_whatsapp,
        sticker=sticker_dto
    )
    
    return request_dto