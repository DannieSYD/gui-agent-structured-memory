"""Explicit GUI gestures compiled to the existing restricted desktop bridge."""
import ast
import math

from jsonschema import Draft7Validator

from examples.osworld import validate_command


def object_schema(properties, required):
    return {'type':'object','properties':properties,'required':required,'additionalProperties':False}


NUMBER={'type':'number','minimum':0}
INTEGER={'type':'integer','minimum':0}
BUTTON={'enum':['left','middle','right']}
KEY={'type':'string','minLength':1}
SHAPES={
    'click':({'x':INTEGER,'y':INTEGER,'button':BUTTON,'clicks':{'type':'integer','minimum':1},'interval':NUMBER},['x','y']),
    'move':({'x':INTEGER,'y':INTEGER,'duration':NUMBER},['x','y']),
    'drag':({'x':INTEGER,'y':INTEGER,'duration':NUMBER,'button':BUTTON},['x','y']),
    'type':({'text':{'type':'string'},'interval':NUMBER},['text']),
    'press':({'key':KEY,'presses':{'type':'integer','minimum':1},'interval':NUMBER},['key']),
    'hotkey':({'keys':{'type':'array','items':KEY,'minItems':1}},['keys']),
    'key_down':({'key':KEY},['key']), 'key_up':({'key':KEY},['key']),
    'mouse_down':({'button':BUTTON},[]), 'mouse_up':({'button':BUTTON},[]),
    'scroll':({'amount':{'type':'integer'},'axis':{'enum':['vertical','horizontal']}},['amount']),
    'wait':({'seconds':NUMBER},['seconds']),
}
STEP={'oneOf':[object_schema({'op':{'const':op},**props},['op',*required])for op,(props,required)in SHAPES.items()]}
PARAMETERS=object_schema({'steps':{'type':'array','items':STEP,'minItems':1,'maxItems':128},
                          'control':{'enum':['WAIT','DONE','FAIL']}},[])
PARAMETERS['oneOf']=[{'required':['steps'],'not':{'required':['control']}},
                     {'required':['control'],'not':{'required':['steps']}}]
KEYS=set('abcdefghijklmnopqrstuvwxyz0123456789`~!@#$%^&*()-_=+[]{}\\|;:\'",.<>/? ')
KEYS.update({'ctrl','ctrlleft','ctrlright','alt','altleft','altright','shift','shiftleft','shiftright',
             'win','winleft','winright','command','option','enter','return','esc','escape','tab','space',
             'backspace','delete','del','insert','home','end','left','right','up','down','pageup','pagedown',
             'pgup','pgdn','capslock','numlock','scrolllock','pause','printscreen','apps','decimal',
             'add','subtract','multiply','divide','separator'})
KEYS.update('f'+str(i)for i in range(1,25))


class ArgumentError(ValueError):
    def __init__(self,field,message):
        self.field=field
        super().__init__(field+': '+message)


def compile_action(arguments, memory=None):
    """No imports/assignments/expressions come from the model; no side effects."""
    errors=list(Draft7Validator(PARAMETERS).iter_errors(arguments))
    if errors:
        error=errors[0]
        # A oneOf failure can otherwise print the entire schema rather than
        # the useful failing field in one known gesture.
        if isinstance(arguments,dict)and isinstance(arguments.get('steps'),list):
            for i,step in enumerate(arguments['steps']):
                if not isinstance(step,dict)or step.get('op')not in SHAPES:
                    raise ArgumentError(f'steps[{i}].op','choose an explicitly supported GUI gesture')
                props,required=SHAPES[step['op']]
                sub=next(Draft7Validator(object_schema({'op':{'const':step['op']},**props},['op',*required])).iter_errors(step),None)
                if sub:
                    field='.'.join(map(str,sub.absolute_path))
                    raise ArgumentError(f'steps[{i}]'+('.'+field if field else ''),sub.message)
        raise ArgumentError('.'.join(map(str,error.absolute_path))or'arguments',error.message)
    if 'control'in arguments:return arguments['control']
    width=height=None
    if memory is not None and memory.image_versions:
        roots=[key for key,meta in memory.image_versions.items()if key==meta['root_image_id']]
        if roots:
            frame=memory.frame_array(roots[-1]);height,width=frame.shape[:2]
    calls=['import pyautogui, time']
    for i,step in enumerate(arguments['steps']):
        op=step['op'];path=f'steps[{i}]'
        for field,value in step.items():
            if isinstance(value,(int,float))and not math.isfinite(value):raise ArgumentError(path+'.'+field,'must be finite')
        if width is not None and'x'in step and not(0<=step['x']<width and 0<=step['y']<height):
            raise ArgumentError(path+'.x/y',f'must lie in current screenshot [0,{width}) x [0,{height}); no coordinate clamping')
        for key in step.get('keys',[]) + ([step['key']]if'key'in step else[]):
            if key not in KEYS:raise ArgumentError(path+'.key(s)','unsupported key '+repr(key)+'; use exact key names')
        if op=='type'and any(ord(c)>127 for c in step['text']):
            raise ArgumentError(path+'.text','the existing typewrite bridge supports ASCII; no clipboard or Unicode substitution is performed')
        if op=='click':call=f"pyautogui.click({step['x']!r}, {step['y']!r}, clicks={step.get('clicks',1)!r}, interval={step.get('interval',0)!r}, button={step.get('button','left')!r})"
        elif op in {'move','drag'}:
            method='moveTo'if op=='move'else'dragTo';extra=''if op=='move'else', button='+repr(step.get('button','left'))
            call=f"pyautogui.{method}({step['x']!r}, {step['y']!r}, duration={step.get('duration',0)!r}{extra})"
        elif op=='type':call=f"pyautogui.typewrite({step['text']!r}, interval={step.get('interval',0)!r})"
        elif op=='press':call=f"pyautogui.press({step['key']!r}, presses={step.get('presses',1)!r}, interval={step.get('interval',0)!r})"
        elif op=='hotkey':call='pyautogui.hotkey('+', '.join(map(repr,step['keys']))+')'
        elif op in {'key_down','key_up'}:call=f"pyautogui.{'keyDown'if op=='key_down'else'keyUp'}({step['key']!r})"
        elif op in {'mouse_down','mouse_up'}:call=f"pyautogui.{'mouseDown'if op=='mouse_down'else'mouseUp'}(button={step.get('button','left')!r})"
        elif op=='scroll':call=f"pyautogui.{'hscroll'if step.get('axis')=='horizontal'else'scroll'}({step['amount']!r})"
        else:call=f"time.sleep({step['seconds']!r})"
        calls.append(call)
    command='\n'.join(calls)
    validate_command(command)
    ast.parse(command)
    return command
