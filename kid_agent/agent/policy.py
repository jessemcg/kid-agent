from ..games.metadata import BUILD_BRIEF_LIMIT, CARD_LIMITS, PLAN_SUMMARY_LIMITS
from ..paths import RESOURCES


def obj(**fields):
    return {'type': 'object', 'properties': fields, 'additionalProperties': False,
            'required': [k for k in fields if k != 'offset']}


def string(limit):
    return {'type': 'string', 'maxLength': limit}


ROLES = {
    'learn-starters': {},
    'learn-tutor': {
        'search_topic': ('Consult one English Wikipedia article by short public topic. Optionally name the specific visual teaching point.',
                         {**obj(query=string(120), visual_focus=string(120)), 'required': ['query']}),
    },
    'create-planner': {
        'offer_choices': ('For a clarification, ask one short question in your answer and call this with two '
                          'distinct, nonempty labels, at most 70 characters each. Do not repeat the choices in your answer.',
                          obj(first=string(70), second=string(70))),
        'offer_plan': ('Offer short, single-line summary fields and a required plain-text build_brief '
                       'for the builder. Include storyboard for visual plans: up to three short illustrated beats, '
                       'one per line, shown to the child before approval.',
                       {**obj(**{field: string(limit) for field, limit in PLAN_SUMMARY_LIMITS.items()},
                              storyboard=string(480), build_brief=string(BUILD_BRIEF_LIMIT)),
                        'required': [*PLAN_SUMMARY_LIMITS, 'build_brief']}),
    },
    'create-worker': {
        'open_playtest': ('Open the current staged files in the offline player for GUI testing. Call again after edits. Does not submit or save.', obj()),
        'set_cover': ('Stage the library cover from original standalone SVG art (320×240 viewBox). '
                      'Use paths, shapes, groups and gradients with presentation attributes; no CSS, text, '
                      'use, filters, embedded images or external references. Only for new games or a requested cover change.',
                      obj(svg=string(24000))),
        'list_files': ('List files in the staging copy.', obj()),
        'read_file': ('Read a staged text file. Use next as offset to read more.',
                      obj(path=string(400), offset={'type': 'integer', 'minimum': 0, 'maximum': 2097152})),
        'write_file': ('Write a complete UTF-8 text game file in staging only.', obj(path=string(400), text=string(48000))),
        'delete_file': ('Remove an allowed text file from staging only.', obj(path=string(400))),
        'submit_preview': ('Validate the staging copy for manual preview. Ends file edits.', obj()),
    },
}


def worker_tools(*, direct):
    tools = ROLES['create-worker']
    if not direct:
        return tools
    return {**tools, 'submit_preview': (
        'Validate the staging copy for manual preview and end file edits. Optionally propose only the Play card '
        'lines this change affects. Omit unchanged lines and send {} if none are affected.',
        {**obj(**{field: string(limit) for field, limit in CARD_LIMITS.items()}), 'required': []})}


def prompt(role, age):
    directory = RESOURCES / 'skills'
    skill = (directory / role / 'SKILL.md').read_text().split('---', 2)[2].strip()
    return (directory / 'age.md').read_text().replace('AGE', str(age)) + '\n\n' + skill
