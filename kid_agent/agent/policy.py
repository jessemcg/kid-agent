from ..paths import RESOURCES


def obj(**fields):
    return {'type': 'object', 'properties': fields, 'additionalProperties': False,
            'required': [k for k in fields if k != 'offset']}


def string(limit):
    return {'type': 'string', 'maxLength': limit}


ROLES = {
    'learn-starters': {},
    'learn-tutor': {
        'search_topic': ('Search a general educational topic for a few attributed snippets.', obj(query=string(120))),
        'picture_options': ('Find approved picture IDs matching a general topic.', obj(query=string(120))),
        'choose_picture': ('Select a relevant picture from the approved IDs returned this turn.', obj(id=string(40))),
    },
    'play-guide': {},
    'create-planner': {
        'offer_choices': ('Offer two short choices for the single question in your answer.', obj(first=string(70), second=string(70))),
        'offer_plan': ('Offer the plan for the child to review and approve.',
                       obj(title=string(70), goal=string(240), controls=string(240), check=string(300), changes=string(1200))),
    },
    'create-worker': {
        'list_files': ('List files in the staging copy.', obj()),
        'read_file': ('Read a staged text file. Use next as offset to read more.',
                      obj(path=string(400), offset={'type': 'integer', 'minimum': 0, 'maximum': 2097152})),
        'write_file': ('Write a complete UTF-8 text game file in staging only.', obj(path=string(400), text=string(48000))),
        'delete_file': ('Remove an allowed text file from staging only.', obj(path=string(400))),
        'submit_preview': ('Validate the staging copy for manual preview. Ends file edits.', obj()),
    },
}


def prompt(role, age):
    directory = RESOURCES / 'skills'
    skill = (directory / role / 'SKILL.md').read_text().split('---', 2)[2].strip()
    return (directory / 'age.md').read_text().replace('AGE', str(age)) + '\n\n' + skill
