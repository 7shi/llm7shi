import base64
import json
import re
from pathlib import Path
from xml.dom.minidom import Document, Element

from .image import Image

def escape_cdata_content(s: str) -> str:
    """Escape CDATA end tags (]]>) to prevent XML parsing issues.

    Inserts a space before the final '>' of any ']]>' sequence.
    """
    # mbox-style escaping (like ">From "): pragmatic text fix-up, keeps raw logs maximally readable
    if not isinstance(s, str):
        s = str(s)
    return re.sub(r"\]\](\s*)\>", lambda m: f"]]{m.group(1)} >", s)

def unescape_cdata_content(s: str) -> str:
    """Restore escaped CDATA end tags by removing the inserted space."""
    if not isinstance(s, str):
        s = str(s)
    return re.sub(r"\]\](\s*)\s\>", lambda m: f"]]{m.group(1)}>", s)

def image_to_xml(doc: Document, source) -> Element:
    """Convert an image source to an <image> element.

    Images with a path are saved as a reference so the XML stays readable;
    only images given as bytes, which have no path, are embedded as Base64.
    """
    image_el = doc.createElement("image")
    if isinstance(source, (str, Path)):
        image_el.setAttribute("src", str(source))
        return image_el
    image = Image.load(source)
    if image.path:
        image_el.setAttribute("src", image.path)
    image_el.setAttribute("mime", image.mime_type)
    if not image.path:
        image_el.appendChild(doc.createTextNode(image.to_base64()))
    return image_el

def xml_to_image(image_el) -> Image:
    """Convert an <image> element back to an Image, reading referenced files.

    Since only references are saved, loading fails once a referenced file is
    moved or deleted.
    """
    src = image_el.getAttribute("src")
    if src:
        return Image.load(src)
    data = base64.b64decode("".join(c.data for c in image_el.childNodes if c.nodeType == c.TEXT_NODE))
    return Image(data, image_el.getAttribute("mime"))

def json_text(value) -> str:
    """JSON for a CDATA section: kept readable (non-ASCII as-is) like the message text."""
    return json.dumps(value, ensure_ascii=False)

def cdata_text(el) -> str:
    """Read the first CDATA section directly under `el`, undoing prepare_text's wrapping."""
    for child in el.childNodes:
        if child.nodeType == child.CDATA_SECTION_NODE:
            return unescape_cdata_content(child.data.removeprefix("\n"))
    return ""

def messages_to_xml(messages, response: str = None) -> Document:
    """Convert messages (list of dicts, or a single prompt string) and an optional
    assistant response to a minidom Document object.
    """
    doc = Document()
    messages_el = doc.createElement("messages")
    doc.appendChild(messages_el)

    def prepare_text(s: str) -> str:
        if not isinstance(s, str):
            s = str(s)
        # rstrip to prevent duplicate newlines, then wrap with \n for readability
        return f"\n{escape_cdata_content(s.rstrip())}\n"

    # Append input messages
    if isinstance(messages, list):
        for msg in messages:
            if isinstance(msg, dict):
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                msg_el = doc.createElement("message")
                msg_el.setAttribute("role", role)
                if role == "tool":
                    msg_el.setAttribute("tool_call_id", msg.get("tool_call_id", ""))
                    msg_el.setAttribute("name", msg.get("name", ""))
                for source in msg.get("images") or []:
                    msg_el.appendChild(image_to_xml(doc, source))
                # CDATA avoids escaping <, & etc., keeping raw conversation text readable in the XML;
                # omitted for a call turn without text, which reads back as ""
                if content or not msg.get("tool_calls"):
                    cdata = doc.createCDATASection(prepare_text(content))
                    msg_el.appendChild(cdata)
                # after the content, which xml_to_messages reads as the first direct CDATA child
                for call in msg.get("tool_calls") or []:
                    call_el = doc.createElement("tool_call")
                    call_el.setAttribute("id", call["id"])
                    call_el.setAttribute("name", call["name"])
                    call_el.appendChild(doc.createCDATASection(prepare_text(json_text(call["arguments"]))))
                    msg_el.appendChild(call_el)
                if msg.get("provider_data"):
                    data_el = doc.createElement("provider_data")
                    data_el.appendChild(doc.createCDATASection(prepare_text(json_text(msg["provider_data"]))))
                    msg_el.appendChild(data_el)
                messages_el.appendChild(msg_el)
    elif isinstance(messages, str):
        msg_el = doc.createElement("message")
        msg_el.setAttribute("role", "user")
        cdata = doc.createCDATASection(prepare_text(messages))
        msg_el.appendChild(cdata)
        messages_el.appendChild(msg_el)

    # Append assistant response if provided
    if response is not None:
        msg_el = doc.createElement("message")
        msg_el.setAttribute("role", "assistant")
        cdata = doc.createCDATASection(prepare_text(response))
        msg_el.appendChild(cdata)
        messages_el.appendChild(msg_el)

    return doc

def xml_to_str(doc: Document) -> str:
    """Serialize a minidom Document to a flat XML string (no indentation, newline-separated)."""
    # indent="" avoids indentation eating into CDATA content while still newline-separating tags
    return doc.toprettyxml(indent="", encoding="utf-8").decode("utf-8")

def xml_to_messages(doc: Document) -> list:
    """Convert a minidom Document back to LLM interaction messages, unescaping CDATA tags.

    Args:
        doc: minidom Document representing the messages

    Returns:
        List of message dictionaries with 'role' and 'content', plus 'images'
        when the message has <image> elements (referenced files are read here)
    """
    history = []
    for message in doc.getElementsByTagName("message"):
        role = message.getAttribute("role")
        msg = {"role": role}
        if role == "tool":
            msg["tool_call_id"] = message.getAttribute("tool_call_id")
            msg["name"] = message.getAttribute("name")
        msg["content"] = cdata_text(message)
        images = [xml_to_image(el) for el in message.getElementsByTagName("image")]
        if images:
            msg["images"] = images
        tool_calls = [
            {"id": el.getAttribute("id"), "name": el.getAttribute("name"),
             "arguments": json.loads(cdata_text(el) or "{}")}
            for el in message.getElementsByTagName("tool_call")
        ]
        if tool_calls:
            msg["tool_calls"] = tool_calls
        for el in message.getElementsByTagName("provider_data"):
            msg["provider_data"] = json.loads(cdata_text(el))
        history.append(msg)
    return history
