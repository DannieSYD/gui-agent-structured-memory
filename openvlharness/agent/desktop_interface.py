"""Versioned desktop observations and one shared coordinate-action executor."""

import ast
import base64
from dataclasses import asdict, dataclass, field
import hashlib
import io
import json
import math
from pathlib import Path
import re
import threading
import time
import uuid
from xml.etree import ElementTree

from PIL import Image


NS = "https://accessibility.ubuntu.example.org/ns/"
POSITION_ACTIONS = {
    "left_click": "click", "right_click": "rightClick", "double_click": "doubleClick",
    "mouse_move": "moveTo", "left_click_drag": "dragTo",
}
CONTAINERS = {"application", "frame", "document-web", "panel", "filler", "tool-bar"}


def canonical_hash(value):
    serialized = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(serialized).hexdigest()


@dataclass(frozen=True)
class InterfaceConfig:
    name: str
    structure: str
    summary_rows: int
    actions: str
    capture_order: str
    pixel_scale: float = 1.0
    repair_geometry: bool = True
    unicode_text: bool = False

    def __post_init__(self):
        if not isinstance(self.name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", self.name):
            raise ValueError("Interface name must be a nonempty identifier")
        if not isinstance(self.structure, str) or self.structure not in {"none", "summary", "full_visible"}:
            raise ValueError("Unknown structure projection")
        if type(self.summary_rows) is not int or self.summary_rows < 1:
            raise ValueError("summary_rows must be a positive integer")
        if not isinstance(self.actions, str) or self.actions not in {"coordinates", "ids_and_coordinates"}:
            raise ValueError("Unknown action interface")
        if self.actions == "ids_and_coordinates" and self.structure == "none":
            raise ValueError("Element IDs require a structure projection")
        if not isinstance(self.capture_order, str) or self.capture_order not in {"pixels_then_structure", "structure_then_pixels"}:
            raise ValueError("Unknown capture order")
        if (type(self.pixel_scale) not in (int,float) or not math.isfinite(self.pixel_scale)
                or not 0 < self.pixel_scale <= 1):
            raise ValueError('pixel_scale must be greater than zero and at most one')
        object.__setattr__(self,'pixel_scale',float(self.pixel_scale))
        if type(self.repair_geometry) is not bool:
            raise ValueError('repair_geometry must be a boolean')
        if type(self.unicode_text) is not bool:
            raise ValueError('unicode_text must be a boolean')

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text())
        fields=set(cls.__dataclass_fields__)
        required=fields-{'pixel_scale','repair_geometry','unicode_text'}
        if not isinstance(data, dict) or not required<=set(data)<=fields:
            raise ValueError("Interface config must contain the five required fields and only documented options")
        return cls(**data)

    @property
    def sha256(self):
        return canonical_hash(asdict(self))


def attribute(node, namespace, key):
    return node.get(f"{{{NS}{namespace}}}{key}")


@dataclass(frozen=True)
class VisibleNode:
    role: str
    name: str
    text: str
    bounds: tuple
    selected: bool
    enabled: bool | None
    focused: bool
    path: tuple
    raw_bounds: tuple
    geometry_offset: tuple = (0, 0)


def visible_nodes(xml, domain, screen, *, repair_geometry=False, adjustments=None):
    if not xml:
        return []
    root = ElementTree.fromstring(xml)
    app_name = "soffice" if domain.startswith("libreoffice_") else "Google Chrome" if domain == "chrome" else None
    apps = [node for node in root if node.get("name") == app_name] if app_name else [
        app for app in root if any(attribute(n, "state", "active") == "true" for n in app.iter())]
    rows = []
    width, height = screen

    def geometry(node):
        position = attribute(node, "component", "screencoord")
        dimensions = attribute(node, "component", "size")
        if not position or not dimensions:
            return None
        values = (*ast.literal_eval(position), *ast.literal_eval(dimensions))
        return values if len(values) == 4 and all(type(v) is int for v in values) else None

    def collect(node, path, parent=None, offset=(0, 0), *, soffice=False,
                calc_scope=False, calc_frame=None):
        if node.tag == 'frame' and soffice:
            title = (node.get('name') or '').strip()
            if title == 'LibreOffice Calc' or title.endswith(' - LibreOffice Calc'):
                calc_scope, calc_frame = True, title
            elif ' - LibreOffice ' in title:
                # Another document window may share the same soffice process.
                calc_scope, calc_frame = False, None
        # Native GTK widgets already use their own live origin. VCL descendants
        # share a cached origin until the next pointer event in affected builds.
        native = attribute(node, "attributes", "toolkit") == "gtk"
        if native:
            offset = (0, 0)
        if (repair_geometry and soffice and calc_scope and node.tag == "root-pane"
                and parent is not None and parent.tag == "panel"
                and attribute(parent, "attributes", "toolkit") == "gtk"
                and not native):
            anchor, embedded = geometry(parent), geometry(node)
            visible_pair = all(attribute(n, "state", s) == "true"
                               for n in (parent, node) for s in ("visible", "showing"))
            if (visible_pair and anchor and embedded and anchor[2:] == embedded[2:]
                    and min(anchor[2:]) > 0 and min(anchor[:2]) >= 0):
                offset = (anchor[0]-embedded[0], anchor[1]-embedded[1])
                if adjustments is not None:
                    adjustments.append({"method": "calc_gtk_embedding_origin_v1", "path": list(path),
                        "anchor_path": list(path[:-1]), "anchor_bounds_xywh": list(anchor),
                        "raw_bounds_xywh": list(embedded), "offset": list(offset),
                        "calc_frame": calc_frame,
                        "scope_source": "source_frame_title" if calc_frame else "legacy_calc_domain",
                        "scope": "vcl_descendants_until_native_gtk_boundary"})
        position = attribute(node, "component", "screencoord")
        dimensions = attribute(node, "component", "size")
        showing = attribute(node, "state", "showing") == "true"
        visible = attribute(node, "state", "visible") == "true"
        if showing and visible and position and dimensions:
            x, y = ast.literal_eval(position)
            w, h = ast.literal_eval(dimensions)
            if all(type(v) is int for v in (x, y, w, h)) and w > 0 and h > 0:
                dx, dy = offset
                box = (max(0, x+dx), max(0, y+dy), min(width, x+w+dx), min(height, y+h+dy))
                if box[2] > box[0] and box[3] > box[1]:
                    enabled = attribute(node, "state", "enabled")
                    rows.append(VisibleNode(node.tag, (node.get("name") or "").strip(),
                                            (node.text or "").strip(), box,
                                            attribute(node, "state", "selected") == "true",
                                            None if enabled is None else enabled == "true",
                                            attribute(node, "state", "focused") == "true", path,
                                            (x, y, x+w, y+h), offset))
        for index, child in enumerate(node):
            collect(child, path + (index,), node, offset, soffice=soffice,
                    calc_scope=calc_scope, calc_frame=calc_frame)

    for index, app in enumerate(apps):
        collect(app, (index,), soffice=app.get('name') == 'soffice',
                calc_scope=domain == 'libreoffice_calc')
    return rows


def summary_nodes(nodes, instruction, limit):
    """Preserve A3's task-aware projection and ordering for H0."""
    def keywords(value):
        return {word for word in re.findall("[a-z0-9]+", value.casefold()) if len(word) >= 4}

    terms = keywords(instruction)
    candidates = [n for n in nodes if n.role not in CONTAINERS and (n.name or n.text)
                  and n.raw_bounds[0] >= 0 and n.raw_bounds[1] >= 26]

    def priority(node):
        hit = len(terms & keywords(node.text[:95] + " " + node.name[:65]))
        weight = node.role in {"heading", "push-button", "check-box", "radio-button", "menu-item"}
        return (node.role == "table-cell" and not node.text, -hit, -node.selected, -weight,
                node.bounds[1], node.bounds[0])

    return sorted(candidates, key=priority)[:limit]


@dataclass
class DesktopObservation:
    version: str
    sequence: int
    config_hash: str
    screen: tuple
    png: bytes = field(repr=False)
    xml: str | None = field(repr=False)
    rows: list
    registry: dict = field(repr=False)
    capture_times: dict
    raw_nodes: list = field(repr=False)
    structure_error: dict | None = None
    action_nodes: list = field(default_factory=list, repr=False)
    geometry_adjustments: list = field(default_factory=list)
    repair_geometry: bool = True
    model_png: bytes | None = field(default=None,repr=False)
    model_screen: tuple | None = None
    collection_diagnostics: list = field(default_factory=list)

    def public_record(self):
        return {"observation_id": self.version, "sequence": self.sequence, "config_sha256": self.config_hash,
                "screen": list(self.screen), "screenshot_sha256": hashlib.sha256(self.png).hexdigest(),
                "a11y_sha256": hashlib.sha256(self.xml.encode()).hexdigest() if self.xml is not None else None,
                "model_rows": self.rows, "capture_times": self.capture_times,
                "structure_error": self.structure_error, "repair_geometry": self.repair_geometry,
                "collection_diagnostics":self.collection_diagnostics,
                "geometry_adjustments": self.geometry_adjustments,
                "model_screen":list(self.model_screen or self.screen),
                "model_screenshot_sha256":hashlib.sha256(self.model_png if self.model_png is not None else self.png).hexdigest(),
                "model_pixel_transform":{'scale_x':(self.model_screen or self.screen)[0]/self.screen[0],
                                          'scale_y':(self.model_screen or self.screen)[1]/self.screen[1]}}

    def messages(self, instruction, history):
        text = f"User task: {instruction}\nRecent actions and results: " + json.dumps(history[-5:])
        text += f"\nObservation ID: {self.version}"
        if self.rows:
            text += "\nAccessibility rows on the same 0–1000 screen grid, bounds [left,top,right,bottom]:\n"
            text += json.dumps(self.rows, ensure_ascii=False)
        text += ("\nReply with one brief Action sentence and one complete computer_use function call. "
                 "Use outer keys name and arguments inside <tool_call>...</tool_call>, including the closing tag. "
                 "Do not output bare action arguments or extended reasoning.")
        return [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(self.model_png if self.model_png is not None else self.png).decode()}},
            {"type": "text", "text": text},
        ]}]


class ActionRejected(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def parse_call(raw):
    if isinstance(raw, dict):
        call = raw
    elif isinstance(raw, str):
        blocks = re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", raw, re.DOTALL)
        if len(blocks) != 1 or raw.count("<tool_call>") != 1 or raw.count("</tool_call>") != 1:
            raise ActionRejected("malformed_output", "Expected exactly one computer_use call")
        try:
            call = json.loads(blocks[0])
        except ValueError as error:
            raise ActionRejected("malformed_output", "Tool call is not valid JSON") from error
    else:
        raise ActionRejected("malformed_output", "Expected a tool call")
    if not isinstance(call, dict) or call.get("name") != "computer_use":
        raise ActionRejected("unknown_tool", "Only computer_use is available")
    if set(call) != {"name", "arguments"} or not isinstance(call["arguments"], dict):
        raise ActionRejected("invalid_arguments", "Expected name and arguments")
    return dict(call["arguments"])


def execution_reference(callback, metadata):
    if callback is None:
        return None
    try:
        return callback(metadata)
    except Exception as error:
        return {"status": "error", "error": {"type": type(error).__name__, "message": str(error)}}


def normalize_action(arguments, observation, config):
    """Both ID and coordinate actions become the same validated PyAutoGUI command."""
    args = dict(arguments)
    declared_version = args.pop("observation_id", observation.version)
    if declared_version != observation.version:
        raise ActionRejected("observation_mismatch", "The call refers to another observation")
    op = args.pop("action", None)
    if not isinstance(op, str):
        raise ActionRejected("invalid_arguments", "Action must be a string")
    metadata = {"action": op, "target_kind": None, "element_id": None, "resolved_coordinate": None}
    if op in POSITION_ACTIONS:
        if set(args) == {"element_id"}:
            element_id = args["element_id"]
            if config.actions != "ids_and_coordinates":
                raise ActionRejected("unavailable_action", "This interface accepts coordinate targets")
            if not isinstance(element_id, str) or element_id not in observation.registry:
                raise ActionRejected("invalid_element_id", "Element ID is absent from this observation")
            node = observation.registry[element_id]
            # Presence is an interface property. Disabled UI controls remain ordinary mouse targets.
            x0, y0, x1, y1 = node.bounds
            coordinate = [round((lo+hi-1)*500/(bound-1)) for lo, hi, bound in
                          ((x0, x1, observation.screen[0]), (y0, y1, observation.screen[1]))]
            metadata.update(target_kind="element_id", element_id=element_id, target_bounds=list(node.bounds))
        elif set(args) == {"coordinate"}:
            coordinate = args["coordinate"]
            metadata["target_kind"] = "coordinate"
        else:
            raise ActionRejected("invalid_arguments", "Specify exactly one coordinate or element_id")
        if (not isinstance(coordinate, (list, tuple)) or len(coordinate) != 2
                or not all(type(value) is int and 0 <= value <= 1000 for value in coordinate)):
            raise ActionRejected("invalid_coordinate", "Coordinates must be two integers in 0–1000")
        absolute = [round(value*(bound-1)/1000) for value, bound in zip(coordinate, observation.screen)]
        metadata.update(coordinate=list(coordinate), resolved_coordinate=absolute)
        values = absolute
        function = "pyautogui." + POSITION_ACTIONS[op]
        suffix = ", duration=0.35" if op == "left_click_drag" else ""
    elif op == "key":
        keys = args.get("keys")
        if set(args) != {"keys"} or not isinstance(keys, list) or not 1 <= len(keys) <= 5 or not all(
                isinstance(key, str) and key.isascii() and 0 < len(key) <= 20 for key in keys):
            raise ActionRejected("invalid_arguments", "Expected one to five ASCII key names")
        if {"alt", "f2"}.issubset(keys) or {"ctrl", "alt", "t"}.issubset(keys):
            raise ActionRejected("unavailable_action", "Terminal shortcuts are outside the desktop contract")
        function, values, suffix = "pyautogui.hotkey", keys, ""
    elif op == "type":
        value = args.get("text")
        if set(args) != {"text"} or not isinstance(value, str) or len(value) > 2400:
            raise ActionRejected("invalid_arguments", "Expected text of at most 2400 characters")
        if not value.isascii():
            if not config.unicode_text:
                raise ActionRejected('invalid_arguments','This frozen interface accepts ASCII text only')
            try:value.encode('utf-8')
            except UnicodeEncodeError as error:raise ActionRejected('invalid_arguments','Text must be valid UTF-8') from error
            if '\x00' in value:raise ActionRejected('invalid_arguments','Unicode clipboard text cannot contain NUL')
            metadata.update(text_method='clipboard_unicode',clipboard_overwritten=True)
            # xclip's clipboard owner outlives this command. It must not inherit
            # the controller's captured pipes, or a successful paste never returns.
            return ("import subprocess, time; subprocess.run(['xclip', '-selection', 'clipboard'], "
                    f"input={value!r}.encode('utf-8'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True); "
                    "pyautogui.hotkey('ctrl', 'v'); time.sleep(0.2)",metadata)
        function, values, suffix = "pyautogui.write", [value], ", interval=0.006"
    elif op == "scroll":
        value = args.get("pixels", 0)
        if set(args) - {"pixels"} or type(value) is not int:
            raise ActionRejected("invalid_arguments", "Expected signed integer scroll amount")
        steps = max(-40, min(40, value))
        metadata["scroll_normalization"] = {"requested": value, "wheel_steps": steps}
        function, values, suffix = "pyautogui.scroll", [steps], ""
    elif op == "wait":
        value = args.get("time", 1)
        if set(args) - {"time"} or type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 4:
            raise ActionRejected("invalid_arguments", "Wait must be between zero and four seconds")
        function, values, suffix = "time.sleep", [value], ""
    elif op == "terminate":
        status = args.get("status", "success")
        if set(args) - {"status"} or not isinstance(status, str) or status not in {"success", "failure"}:
            raise ActionRejected("invalid_arguments", "Unknown terminal status")
        return ("DONE" if status == "success" else "FAIL"), metadata
    else:
        raise ActionRejected("unavailable_action", "Unknown computer_use action")
    return f"{function}({', '.join(repr(value) for value in values)}{suffix})", metadata


class DesktopInterface:
    """Serialize snapshot publication and execution, binding each call to its input."""

    def __init__(self, config, episode_id=None, *, repair_geometry=None):
        self.config = config
        self.repair_geometry = config.repair_geometry if repair_geometry is None else repair_geometry
        self.episode_id = episode_id or uuid.uuid4().hex
        self.observation = None
        self.sequence = 0
        self.consumed = False
        self.finished = False
        self.lock = threading.RLock()

    def observe(self, png, xml, domain, instruction, capture_times=None):
        with self.lock:
            if self.finished:
                raise ValueError("The episode has terminated")
            with Image.open(io.BytesIO(png)) as image:
                screen = image.size
                model_screen=tuple(max(1,round(size*self.config.pixel_scale)) for size in screen)
                model_png=png
                if model_screen!=screen:
                    buffer=io.BytesIO()
                    image.resize(model_screen,Image.Resampling.LANCZOS).save(buffer,format='PNG')
                    model_png=buffer.getvalue()
            if min(screen) < 2:
                raise ValueError("Screenshot dimensions must be at least two pixels")
            self.sequence += 1
            version = f"{self.episode_id}.{self.sequence}"
            structure_error = None
            if xml is not None and not isinstance(xml, str):
                structure_error = {"type": "invalid_structure", "message": "a11y response must be XML text"}
                xml = None
            adjustments = [];diagnostics=[]
            try:
                nodes = visible_nodes(xml, domain, screen)
                action_nodes = visible_nodes(xml, domain, screen, repair_geometry=self.repair_geometry,
                                             adjustments=adjustments) if self.repair_geometry else nodes
                if xml and 'e1-collection-status' in xml:
                    diagnostics=[{'status':node.get('e1-collection-status'),
                                  'row_base':node.get('e1-row-base'),'column_base':node.get('e1-column-base')}
                                 for node in ElementTree.fromstring(xml).iter('table') if node.get('e1-collection-status')]
            except (ValueError, SyntaxError, TypeError, ElementTree.ParseError) as error:
                nodes = []
                action_nodes = []
                adjustments = []
                structure_error = {"type": type(error).__name__, "message": str(error)}
            if self.config.structure == "none":
                selected = []
            elif self.config.structure == "summary":
                selected = summary_nodes(action_nodes, instruction, self.config.summary_rows)
            else:
                selected = [node for node in action_nodes if node.role not in CONTAINERS]
            model_rows, registry = [], {}
            for index, node in enumerate(selected):
                summary = self.config.structure == "summary"
                row = {"role": node.role, "name": node.name[:65] if summary else node.name,
                       "text": node.text[:95] if summary else node.text,
                       "bounds": [round(value*1000/bound) for value, bound in zip(node.bounds, screen*2)],
                       "selected": node.selected}
                if not summary:
                    row.update(enabled=node.enabled, focused=node.focused, path=list(node.path))
                if self.config.actions == "ids_and_coordinates":
                    element_id = f"{version}/n{index}"
                    row["element_id"] = element_id
                    registry[element_id] = node
                model_rows.append(row)
            self.observation = DesktopObservation(version, self.sequence, self.config.sha256, screen,
                png, xml, model_rows, registry, capture_times or {}, nodes, structure_error,
                action_nodes, adjustments, self.repair_geometry,model_png,model_screen,diagnostics)
            self.consumed = False
            return self.observation

    def execute(self, raw, observation_id, executor, *, before=None, after=None, persist=None):
        with self.lock:
            receipt = {"action_id": uuid.uuid4().hex, "observation_id": observation_id,
                       "config_sha256": self.config.sha256, "raw_call": raw, "status": "rejected",
                       "attempted": False, "contract_violation": False, "command": None,
                       "created_ns": time.monotonic_ns(), "execution_started_ns": None,
                       "execution_ended_ns": None, "truth_before_execution": None, "truth_after_execution": None}
            try:
                if self.observation is None or observation_id != self.observation.version:
                    raise ActionRejected("observation_mismatch", "Observation has been superseded or is unknown")
                if self.finished or self.consumed:
                    raise ActionRejected("observation_consumed", "This observation already produced an action")
                command, metadata = normalize_action(parse_call(raw), self.observation, self.config)
                receipt.update(command=command, **metadata)
            except ActionRejected as error:
                receipt.update(error={"code": error.code, "message": str(error)}, contract_violation=True)
            else:
                receipt["truth_before_execution"] = execution_reference(before, metadata)
                receipt["status"] = "started"
                if persist:
                    persist(dict(receipt))
                # Consume before entering the driver: a partial or interrupted action must not be replayed.
                self.consumed = True
                receipt["attempted"] = True
                receipt["execution_started_ns"] = time.monotonic_ns()
                try:
                    result = executor(command)
                    receipt["result"] = result
                    ok = isinstance(result, dict) and type(result.get("returncode")) is int and result["returncode"] == 0
                    receipt["status"] = "executed" if ok else "execution_failed"
                    if ok and command in {"DONE", "FAIL"}:
                        self.finished = True
                except Exception as error:
                    receipt.update(status="execution_failed", error={"code": "driver_error", "message": str(error)})
                finally:
                    receipt["execution_ended_ns"] = time.monotonic_ns()
                    receipt["truth_after_execution"] = execution_reference(after, metadata)
            receipt["recorded_ns"] = time.monotonic_ns()
            if persist:
                persist(receipt)
            return receipt


def system_prompt(config):
    observation = "the current screenshot" if config.structure == "none" else "the current screenshot and accessibility rows"
    target_properties = {"coordinate": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2}}
    if config.actions == "ids_and_coordinates":
        target_properties["element_id"] = {"type": "string"}
    properties = {"action": {"enum": [*POSITION_ACTIONS, "key", "type", "scroll", "wait", "terminate"]},
                  **target_properties, "keys": {"type": "array"}, "text": {"type": "string"},
                  "pixels": {"type": "integer"}, "time": {"type": "number"},
                  "status": {"enum": ["success", "failure"]}}
    schema = {"type": "function", "function": {"name": "computer_use", "parameters": {
        "type": "object", "properties": properties, "required": ["action"]}}}
    target = "Use coordinates for pointer actions."
    if config.actions == "ids_and_coordinates":
        target = ("Prefer an element_id copied exactly from this observation for a suitable visible target. "
                  "Use one coordinate as a fallback. IDs expire with the observation.")
    if config.unicode_text:target+=' Unicode type uses the clipboard and replaces its text.'
    return (f"Use a mouse and keyboard to interact with the Ubuntu desktop. You have no terminal. Consult {observation}. "
            "Coordinates are on a 0–1000 screen grid. Click the center of a target. Inspect the updated screen after each action. "
            "If the previous action did not help, try a different approach. Save any requested file.\n"
            f"{target}\n<tools>\n{json.dumps(schema)}\n</tools>\n"
            "For each response, write Action: followed by one short sentence, then a single <tool_call> block "
            "in this exact envelope (choose arguments for the actual task):\n"
            '<tool_call>\n{"name":"computer_use","arguments":{"action":"left_click","coordinate":[240,370]}}\n</tool_call>\n'
            "Include both outer fields name and arguments and the closing </tool_call> tag. Do not emit long explanations. "
            "Use key with a list of keys, type with text, and terminate with status. "
            "The legacy scroll field pixels denotes signed wheel steps and is capped at 40 steps.")
