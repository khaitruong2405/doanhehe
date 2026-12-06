import json, uuid

p = r'E:\tu hoc embedded\esp32cyd\esp32cyd.eez-project'
with open(p, 'r', encoding='utf-8') as f:
    d = json.load(f)

# 1. Add header_date and header_time variables
gvs = d['variables']['globalVariables']
names = [g.get('name') for g in gvs]
if 'header_date' not in names:
    gvs.append({
        'objID': str(uuid.uuid4()),
        'name': 'header_date',
        'type': 'string',
        'defaultValue': '14/11',
        'previewValue': '14/11'
    })
if 'header_time' not in names:
    gvs.append({
        'objID': str(uuid.uuid4()),
        'name': 'header_time',
        'type': 'string',
        'defaultValue': '17:05',
        'previewValue': '17:05'
    })

# 2. Add widgets to root children in userPages[0]
root = d['userPages'][0]['components'][0]
child_ids = [c.get('identifier') for c in root.get('children', [])]

if 'lbl_date' not in child_ids:
    lbl_date = {
        'objID': str(uuid.uuid4()),
        'type': 'LVGLLabelWidget',
        'left': 175,
        'top': 10,
        'width': 40,
        'height': 16,
        'customInputs': [],
        'customOutputs': [],
        'style': {
            'objID': str(uuid.uuid4()),
            'useStyle': 'default',
            'conditionalStyles': [],
            'childStyles': []
        },
        'timeline': [],
        'eventHandlers': [],
        'identifier': 'lbl_date',
        'leftUnit': 'px',
        'topUnit': 'px',
        'widthUnit': 'px',
        'heightUnit': 'px',
        'children': [],
        'widgetFlags': 'CLICK_FOCUSABLE|GESTURE_BUBBLE|PRESS_LOCK|SCROLLABLE|SCROLL_CHAIN_HOR|SCROLL_CHAIN_VER|SCROLL_ELASTIC|SCROLL_MOMENTUM|SCROLL_WITH_ARROW|SNAPPABLE',
        'hiddenFlagType': 'literal',
        'clickableFlagType': 'literal',
        'flagScrollbarMode': '',
        'flagScrollDirection': '',
        'scrollSnapX': '',
        'scrollSnapY': '',
        'checkedStateType': 'literal',
        'disabledStateType': 'literal',
        'states': '',
        'localStyles': {
            'objID': str(uuid.uuid4()),
            'definition': {
                'MAIN': {
                    'DEFAULT': {
                        'text_color': '#00E5FF',
                        'text_font': 'MONTSERRAT_10'
                    }
                }
            }
        },
        'group': '',
        'groupIndex': 0,
        'text': 'header_date',
        'textType': 'variable',
        'longMode': 'WRAP',
        'recolor': False,
        'useStaticText': False
    }
    root['children'].append(lbl_date)

if 'lbl_time' not in child_ids:
    lbl_time = {
        'objID': str(uuid.uuid4()),
        'type': 'LVGLLabelWidget',
        'left': 244,
        'top': 10,
        'width': 45,
        'height': 16,
        'customInputs': [],
        'customOutputs': [],
        'style': {
            'objID': str(uuid.uuid4()),
            'useStyle': 'default',
            'conditionalStyles': [],
            'childStyles': []
        },
        'timeline': [],
        'eventHandlers': [],
        'identifier': 'lbl_time',
        'leftUnit': 'px',
        'topUnit': 'px',
        'widthUnit': 'px',
        'heightUnit': 'px',
        'children': [],
        'widgetFlags': 'CLICK_FOCUSABLE|GESTURE_BUBBLE|PRESS_LOCK|SCROLLABLE|SCROLL_CHAIN_HOR|SCROLL_CHAIN_VER|SCROLL_ELASTIC|SCROLL_MOMENTUM|SCROLL_WITH_ARROW|SNAPPABLE',
        'hiddenFlagType': 'literal',
        'clickableFlagType': 'literal',
        'flagScrollbarMode': '',
        'flagScrollDirection': '',
        'scrollSnapX': '',
        'scrollSnapY': '',
        'checkedStateType': 'literal',
        'disabledStateType': 'literal',
        'states': '',
        'localStyles': {
            'objID': str(uuid.uuid4()),
            'definition': {
                'MAIN': {
                    'DEFAULT': {
                        'text_color': '#FFFFFF',
                        'text_font': 'MONTSERRAT_10'
                    }
                }
            }
        },
        'group': '',
        'groupIndex': 0,
        'text': 'header_time',
        'textType': 'variable',
        'longMode': 'WRAP',
        'recolor': False,
        'useStaticText': False
    }
    root['children'].append(lbl_time)

with open(p, 'w', encoding='utf-8') as f:
    json.dump(d, f, indent=4)

print('Updated eez-project with lbl_date and lbl_time successfully!')
