from typing import List, Optional, Union, Dict, Any
from pydantic import BaseModel
from dataclasses import dataclass

# Import existing definitions
from app.models.whatsapp.texts import MessageTextRequest, TextBody
from app.models.whatsapp.buttons import MessageButtonRequest, InteractiveMessage, InteractiveBody, InteractiveAction, Button, Reply
from app.models.whatsapp.images import MessageImageRequest, ImageContent
from app.models.whatsapp.lists import MessageListRequest, InteractiveListMessage, ListBody, ListAction, Section, Row, ListHeader, ListFooter
from app.models.whatsapp.stickers import MessageStickerRequest, StickerContent

# Define missing types (Audio, Video, Document)
@dataclass
class AudioContent:
    link: Optional[str] = None
    id: Optional[str] = None

@dataclass
class MessageAudioRequest:
    to: str
    audio: AudioContent
    messaging_product: str = "whatsapp"
    type: str = "audio"
    recipient_type: str = "individual"

@dataclass
class VideoContent:
    link: Optional[str] = None
    id: Optional[str] = None
    caption: Optional[str] = None

@dataclass
class MessageVideoRequest:
    to: str
    video: VideoContent
    messaging_product: str = "whatsapp"
    type: str = "video"
    recipient_type: str = "individual"

@dataclass
class DocumentContent:
    link: Optional[str] = None
    id: Optional[str] = None
    caption: Optional[str] = None
    filename: Optional[str] = None

@dataclass
class MessageDocumentRequest:
    to: str
    document: DocumentContent
    messaging_product: str = "whatsapp"
    type: str = "document"
    recipient_type: str = "individual"

# Union for all message types
WhatsAppMessage = Union[
    MessageTextRequest,
    MessageButtonRequest,
    MessageImageRequest,
    MessageListRequest,
    MessageStickerRequest,
    MessageAudioRequest,
    MessageVideoRequest,
    MessageDocumentRequest
]

# Alias for backward compatibility in type hints (but not instantiation)
ReplyMessage = WhatsAppMessage

# MessageRequest DTO removed as we use loose Dict[str, Any]

# MessageResponse DTO
class MessageResponse(BaseModel):
    status: str
    messagesReceived: int
    repliesCount: int
    timestamp: int
    requestId: str
    intention: Optional[str] = None
    replies: List[WhatsAppMessage]

    @classmethod
    def create_response(cls, status: str, messages_received: int, replies_count: int, 
                       timestamp: int, request_id: str, replies: List[WhatsAppMessage], 
                       intention: Optional[str] = None):
        return cls(
            status=status,
            messagesReceived=messages_received,
            repliesCount=replies_count,
            timestamp=timestamp,
            requestId=request_id,
            intention=intention,
            replies=replies
        )

# Export types used in reply_factory.py to avoid import errors
# (Even if we refactor reply_factory, it might import them initially)
TextContent = TextBody
# ImageContent is already imported
# StickerContent is already imported
# DocumentContent is defined above
# AudioContent is defined above
# VideoContent is defined above
InteractiveContent = InteractiveMessage
InteractiveButton = Button
InteractiveReply = Reply
InteractiveSection = Section
InteractiveRow = Row
Body = InteractiveBody
Action = InteractiveAction
