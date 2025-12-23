from pydantic import BaseModel
from typing import Optional

class ProductDTO(BaseModel):
    id: Optional[str] = None
    name: Optional[str] = None
    price: float = 0.0
    description: Optional[str] = None
    image_url: Optional[str] = None
    product_url: Optional[str] = None

class MessageDataDTO(BaseModel):
    pass
