"""One import-only builder overlay, independently canceled by the controller."""
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ..learn.search import unsuitable
from .cover import PATH as COVER
from .files import Candidate, FileBroker, IMPORT_CREDITS, file_page, fingerprint, validate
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


@dataclass(frozen=True)
class Assembly:
    files: Mapping[str, bytes]
    credits: Credits
    digest: str

    def matches(self, staged):
        return len(self.files) == len(staged) + 1 and all(self.files.get(name) == raw for name, raw in staged.items())


class ImportBuild:
    def __init__(self, link, playtest, *, make_source=GitHubSource):
        self.source = make_source(link)
        self.playtest = playtest
        self.overlay = FileBroker({})
        self.cover_ready = False
        self.preview = self.declined = self.last_error = None
        self.calls = 0
        self.tested = self.target = self.assembly = self.playing = None
        self.failed_tests = set()

    def close(self):
        self.source.close()
        self.playtest.close()

    def _assembly(self):
        files = self.overlay.files
        if self.assembly is None or not self.assembly.matches(files):
            if not self.cover_ready or COVER not in files:
                raise ValueError('Draw a new cover with set_cover before testing or submitting.')
            credits = self.source.credits(files)
            assembled = {**files, IMPORT_CREDITS: credits.data()}
            validate(assembled)
            self.source.check()
            self.assembly = Assembly(MappingProxyType(assembled), credits, fingerprint(assembled))
        return self.assembly

    def _edited(self):
        self.assembly = self.tested = None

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
            self.tested = self.playing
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
            self._edited()
            return file_page(self.overlay.files)
        if name == 'stage_source_files':
            self.overlay.files = self.source.stage(self.overlay.files, args['files'])
            self._edited()
            return file_page(self.overlay.files)
        if name == 'open_playtest':
            self._check_player()
            assembled = self._assembly()
            self.tested = self.target = self.playing = None
            self.target = {**self.playtest.open(assembled.files), 'fingerprint': assembled.digest}
            self.source.check()
            self.playing = assembled
            return dict(self.target)
        if name == 'submit_preview':
            card = {field: child_line(args[field], limit, field) for field, limit in CARD_LIMITS.items()}
            result = child_line(args['test_result'], 240, 'test result')
            status = args['test_status']
            if status not in ('observed', 'manual'):
                raise ValueError('Repair a known broken game or decline the import.')
            assembled = self._assembly()
            self._check_player()
            if assembled.digest in self.failed_tests:
                raise ValueError('The player failed on these files. Repair them or decline the import.')
            observed = status == 'observed' and self.tested is assembled
            self.source.check()
            self.preview = ImportedPreview(Candidate(assembled.files, MappingProxyType(card)),
                                           assembled.credits, result if observed else MANUAL, observed)
            self.playtest.close()
            return 'Import ready for Kid Agent to save in Play. End the turn now.'
        # Arbitrary new text is allowed, but original attribution survives and
        # the original staged sources and unmodified binaries must remain present.
        result = self.overlay.call(name, args)
        if name == 'set_cover':
            self.cover_ready = True
        if name in ('set_cover', 'write_file', 'replace_text', 'delete_file'):
            self._edited()
        return result

    def _check_player(self):
        if self.target and self.playtest.returncode() not in (None, 0):
            self.failed_tests.add(self.target['fingerprint'])

    def _target(self):
        target = self.target
        if not target or not self.playtest.alive(target['pid']):
            raise ValueError('No active import playtest. Open it first, or report the manual fallback if untested.')
        if not self.playing or self.playing is not self.assembly or not self.playing.matches(self.overlay.files):
            raise ValueError('The files changed. Reopen the playtest after edits.')
        return dict(target)
