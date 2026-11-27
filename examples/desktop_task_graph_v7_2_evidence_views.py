"""Retain verified content when the editor confirms a view-only action."""
from functools import partial
from types import SimpleNamespace

from examples import desktop_task_graph_v7_2_evidence as evidence
from examples import desktop_task_graph_v7_2_nav as navigation


SYSTEM_PROMPT = evidence.SYSTEM_PROMPT
MEMORY_PROMPT = evidence.MEMORY_PROMPT.replace(
    'A navigation click may have unknown effects, so existing proofs can become\nstale.',
    'Writer navigation retains existing proofs when the editor confirms the document is unchanged. '
    'A click that changes content or cannot be checked can still stale those proofs.',
)

# Runs in the disposable guest. The editor exports only to an in-memory stream.
# Neither document content nor its fingerprint is returned to the model.
WRITER_OBSERVER = '''
import hashlib
import subprocess
import time
import xml.etree.ElementTree as ET

PIPE = 'ovh-writer-view-audit'
OFFICE = '{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'
CONFIG = '{urn:oasis:names:tc:opendocument:xmlns:config:1.0}'
VOLATILE_METADATA = {
    '{http://purl.org/dc/elements/1.1/}date',
    '{urn:oasis:names:tc:opendocument:xmlns:meta:1.0}editing-duration',
}

def editor():
    import uno
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver', local)
    address = 'uno:pipe,name=' + PIPE + ';urp;StarOffice.ComponentContext'
    try:
        remote = resolver.resolve(address)
    except Exception:
        if subprocess.run(['pgrep', '-x', 'soffice.bin'], stdout=subprocess.DEVNULL).returncode:
            raise RuntimeError('Writer is unavailable')
        subprocess.Popen(['libreoffice', '--nodefault', '--norestore',
                          '--accept=pipe,name=' + PIPE + ';urp;StarOffice.ServiceManager'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(12):
            try:
                remote = resolver.resolve(address)
                break
            except Exception:
                time.sleep(0.15)
        else:
            raise RuntimeError('Writer observation pipe unavailable')
    desktop = remote.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop', remote)
    doc = desktop.getCurrentComponent()
    if doc is None or not doc.supportsService('com.sun.star.text.TextDocument'):
        raise RuntimeError('The active document is not Writer text')
    return local, desktop, doc

def snapshot(local, doc):
    from com.sun.star.beans import PropertyValue
    out = local.ServiceManager.createInstanceWithContext('com.sun.star.io.SequenceOutputStream', local)
    properties = []
    for name, value in [('FilterName', 'OpenDocument Text Flat XML'), ('OutputStream', out)]:
        prop = PropertyValue()
        prop.Name, prop.Value = name, value
        properties.append(prop)
    doc.storeToURL('private:stream', tuple(properties))
    root = ET.fromstring(out.getWrittenBytes().value)
    if root.find(OFFICE + 'body') is None:
        raise RuntimeError('Writer snapshot has no document body')
    settings = root.find(OFFICE + 'settings')
    if settings is not None:
        for child in list(settings):
            if child.tag == CONFIG + 'config-item-set' and child.get(CONFIG + 'name') == 'ooo:view-settings':
                settings.remove(child)
    # Exporting an unsaved document synthesizes timestamps and elapsed edit time.
    metadata = root.find(OFFICE + 'meta')
    if metadata is not None:
        for child in list(metadata):
            if child.tag in VOLATILE_METADATA:
                metadata.remove(child)
    undo = doc.getUndoManager()
    return (hashlib.sha256(ET.tostring(root)).hexdigest(), doc.isModified(),
            tuple(undo.getAllUndoActionTitles()), tuple(undo.getAllRedoActionTitles()))

before = None
try:
    local, desktop, doc = editor()
    before = snapshot(local, doc)
except Exception:
    pass

exec(compile(__OVH_COMMAND__, '<validated desktop action>', 'exec'))

if before is not None:
    try:
        time.sleep(0.35)
        unchanged = doc == desktop.getCurrentComponent() and before == snapshot(local, doc)
        print('OPENVL_WRITER_VIEW_UNCHANGED' if unchanged else 'OPENVL_WRITER_DOCUMENT_CHANGED')
    except Exception:
        pass
'''
OBSERVATIONS = {
    'OPENVL_WRITER_VIEW_UNCHANGED': 'unchanged',
    'OPENVL_WRITER_DOCUMENT_CHANGED': 'changed',
}


class ObservedController:
    """Preserve the normal DesktopEnv step and capture its guest audit result."""

    def __init__(self, inner):
        self.inner = inner
        self.executions = 0
        self.outcome = 'unavailable'

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def execute_python_command(self, command):
        self.executions += 1
        # The caller already validated every gesture with the standard compiler.
        reply = self.inner.execute_python_command(WRITER_OBSERVER.replace('__OVH_COMMAND__', repr(command)))
        self.outcome = 'unavailable'
        if self.executions == 1 and isinstance(reply, dict) and reply.get('returncode') == 0:
            observed = [OBSERVATIONS[line] for line in (reply.get('output') or '').splitlines() if line in OBSERVATIONS]
            if len(observed) == 1:
                self.outcome = observed[0]
        return reply


class StructuredMemory(evidence.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-evidence-views'

    def observed_navigation_preserves_content(self, arguments, result):
        outcome = result.prepared.get('writer_view_observation')
        if arguments.get('view_navigation') is True and outcome is not None:
            self.event('writer_navigation_checked', outcome=outcome)
            return outcome == 'unchanged'
        return False


class RecordedCapability(navigation.RecordedCapability):
    def execute_inner(self, call, memory, arguments):
        if self.name != 'Desktop_Action' or not arguments.get('view_navigation') or memory.preserves_content(arguments):
            return super().execute_inner(call, memory, arguments)
        env = getattr(self.inner, 'env', None)
        original = getattr(env, 'controller', None)
        if original is None:
            return super().execute_inner(call, memory, arguments)
        observer = ObservedController(original)
        env.controller = observer
        try:
            result = super().execute_inner(call, memory, arguments)
        finally:
            env.controller = original
        result.prepared['writer_view_observation'] = observer.outcome
        return result


def protocol(*, maximum_primary_requests, context_options=None):
    factory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                      context_options=context_options)
    return SimpleNamespace(StructuredMemory=factory, RecordedCapability=RecordedCapability,
                           TaskMemoryCapability=evidence.TaskMemoryCapability,
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
