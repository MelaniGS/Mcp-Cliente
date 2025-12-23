from pydantic import BaseModel
from typing import List, Dict, Optional

class Row(BaseModel):
    id: str
    title: str
    description: Optional[str] = None

class Section(BaseModel):
    title: str
    rows: List[Row]

class ListAction(BaseModel):
    button: str
    sections: List[Section]

class ListHeader(BaseModel):
    text: str
    type: str = "text"

class ListBody(BaseModel):
    text: str

class ListFooter(BaseModel):
    text: str

class InteractiveListMessage(BaseModel):
    type: str = "list"
    header: ListHeader
    body: ListBody
    footer: ListFooter
    action: ListAction

class MessageListRequest(BaseModel):
    messaging_product: str = "whatsapp"
    recipient_type: str = "individual"
    to: str
    type: str = "interactive"
    interactive: InteractiveListMessage

def create_list_request(
    to_whatsapp: str, 
    header_text: str,
    body_text: str, 
    footer_text: str,
    button_text: str,
    section_title: str,
    rows_data: List[Dict[str, str]]
) -> MessageListRequest:
    
    if not (1 <= len(rows_data) <= 10):
         raise ValueError("El mensaje de lista requiere entre 1 y 10 filas.")
         
    list_of_rows = [
        Row(id=row['id'], title=row['title'], description=row.get('description')) 
        for row in rows_data
    ]
    
    section_dto = Section(title=section_title, rows=list_of_rows)
    action_dto = ListAction(button=button_text, sections=[section_dto])
    header_dto = ListHeader(text=header_text)
    body_dto = ListBody(text=body_text)
    footer_dto = ListFooter(text=footer_text)
    
    interactive_dto = InteractiveListMessage(
        header=header_dto,
        body=body_dto,
        footer=footer_dto,
        action=action_dto
    )
    
    request_dto = MessageListRequest(
        to=to_whatsapp,
        interactive=interactive_dto
    )
    
    return request_dto