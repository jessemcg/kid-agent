"""App-owned workhorse endpoint. No GTK, projects, Pi launch or parent credentials."""
from ._model_store import fail, parse, serve, snapshot
from .paths import config, existing_private_dir
from .settings import Preferences, MODEL


def resolve():
    path = config() / 'settings.json'
    if path.parent.exists():
        existing_private_dir(path.parent)
    snap = snapshot(path)
    raw = parse(snap['bytes'])
    if snap['revision'] != 'missing' and (raw.get('schema') != 1 or snap['mode'] & 0o077):
        fail('invalid_schema')
    prefs = Preferences.load()
    slots = []
    for role in ('tutor', 'planner', 'builder'):
        model = getattr(prefs, role)
        if not model:
            slots.append(dict(inactive=True, public=dict(slot_id=role,status='unconfigured',reason='no_named_model_selection')))
            continue
        provider, model_id = model.split('/', 1)
        def validate(target):
            selection = target['provider'] + '/' + target['model']
            if len(selection) > 240 or not MODEL.fullmatch(selection):
                fail('incompatible_slot')
        def replace(settings, target, role=role):
            validate(target)
            settings[role] = target['provider'] + '/' + target['model']
        slots.append(dict(role='preferences', validate=validate, replace=replace, public=dict(slot_id=role, identity=dict(provider=provider,model=model_id), status='active', workload_kind='embedded-pi', workflow_ids=[role], reasoning=dict(requested=getattr(prefs, role+'_thinking')), connection_kind='pi-managed', compatibility_requirements=dict(image_input=False))))
    return {'preferences':path}, slots


def main(argv):
    return serve('kid-agent', resolve, argv)
