"""One import-only builder overlay, independently canceled by the controller."""
from dataclasses import dataclass
from types import MappingProxyType

from ..learn.search import unsuitable
from .cover import PATH as COVER
from .files import Candidate, FileBroker, IMPORT_CREDITS, fingerprint, validate
from .github import Credits, GitHubSource
from .metadata import CARD_LIMITS, plain

MANUAL = 'The files passed their checks. Try the controls yourself.'


def child_line(value, limit, field):
    value = plain(value, limit, field)
    if not value.isprintable() or unsuitable(value) or any(x in value for x in ('<', '>', '://')):
        raise ValueError(f'Use suitable plain text for {field}.')
    return value


@dataclass(frozen=True)
class ImportedPreview:
    candidate: Candidate
    credits: Credits
    test_result: str
    observed: bool


class ImportBuild:
    def __init__(self, link, playtest, *, make_source=GitHubSource):
        self.source = make_source(link)
        self.playtest = playtest
        self.overlay = FileBroker({})
        self.cover_ready = False
        self.preview = self.declined = self.last_error = None
        self.calls = 0
        self.tested = self.target = None
        self.failed_tests = set()

    def close(self):
        self.source.close()
        self.playtest.close()

    def _assembly(self):
        files = self.overlay.files
        credits = self.source.credits(files)
        if not self.cover_ready or COVER not in files:
            raise ValueError('Draw a new cover with set_cover before testing or submitting.')
        files = {**files, IMPORT_CREDITS: credits.data()}
        validate(files)
        return files, credits

    def call(self, name, args):
        try:
            return self._call(name, args)
        except (ValueError, OSError) as exc:
            if not name.startswith('_'):
                self.last_error = str(exc)[:300]
            raise

    def _call(self, name, args):
        # Decline must remain available after an irreversible source failure.
        if self.source.canceled.is_set() or self.preview or self.declined:
            raise ValueError('This import has ended.')
        if name == 'decline_import':
            self.declined = child_line(args['reason'], 240, 'reason')
            self.playtest.close()
            return 'Import declined. End the turn now.'
        self.source.check()
        if name == '_import_target':  # Authenticated bridge internals, never model tools.
            return self._target()
        if name == '_import_evidence':
            target = self._target()
            if args['pid'] != target['pid'] or args['fingerprint'] != target['fingerprint']:
                raise ValueError('That playtest ended. Reopen the staged game.')
            self.tested = target['fingerprint']
            return True
        self.calls += 1
        if self.calls > 72:
            raise ValueError('This import reached its tool limit.')
        if name == 'list_source_files':
            return self.source.inventory(args.get('offset', 0))
        if name == 'read_source_text':
            return self.source.read(args['path'], args.get('offset', 0))
        if name == 'stage_web_release':
            self.overlay.files = self.source.stage_release(self.overlay.files, args['path'])
            return sorted(self.overlay.files)
        if name == 'stage_source_files':
            self.overlay.files = self.source.stage(self.overlay.files, args['files'])
            return sorted(self.overlay.files)
        if name == 'open_playtest':
            self._check_player()
            files, _ = self._assembly()
            self.tested = self.target = None
            self.target = {**self.playtest.open(files), 'fingerprint': fingerprint(files)}
            return self.target
        if name == 'submit_preview':
            card = {field: child_line(args[field], limit, field) for field, limit in CARD_LIMITS.items()}
            result = child_line(args['test_result'], 240, 'test result')
            status = args['test_status']
            if status not in ('observed', 'manual'):
                raise ValueError('Repair a known broken game or decline the import.')
            files, credits = self._assembly()
            self._check_player()
            digest = fingerprint(files)
            if digest in self.failed_tests:
                raise ValueError('The player failed on these files. Repair them or decline the import.')
            observed = status == 'observed' and self.tested == digest
            self.source.check()
            self.preview = ImportedPreview(Candidate(MappingProxyType(files), MappingProxyType(card)),
                                           credits, result if observed else MANUAL, observed)
            self.playtest.close()
            return 'Import ready for the child’s Try. End the turn now.'
        # Arbitrary new text is allowed, but original attribution survives and
        # the original staged sources and unmodified binaries must remain present.
        result = self.overlay.call(name, args)
        if name == 'set_cover':
            self.cover_ready = True
        return result

    def _check_player(self):
        if self.target and self.playtest.returncode() not in (None, 0):
            self.failed_tests.add(self.target['fingerprint'])

    def _target(self):
        target = self.target
        if not target or not self.playtest.alive(target['pid']):
            raise ValueError('No active import playtest. Open it first, or use manual Try.')
        if fingerprint({**self.overlay.files, IMPORT_CREDITS: self.source.credits(self.overlay.files).data()}) != target['fingerprint']:
            raise ValueError('The files changed. Reopen the playtest after edits.')
        return dict(target)
