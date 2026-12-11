"""Tests for merge_files.

Run from the repository root:

    python -m unittest discover -s tests -t .

Only the standard library is needed; pytest also picks these up.
"""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

import merge_files
from merge_files import (
    SplitFileWriter, _input_roots, _root_labels, is_binary, is_ignored,
    load_ignore_file, main, matches_filters, parse_size,
)

RULE = b'=' * 80


def write(path, data):
    """Create a file (and its parents) from text or bytes; return its path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode('utf-8')
    path.write_bytes(data)
    return path


class TempDirTestCase(unittest.TestCase):
    """Runs each test inside a fresh temporary directory."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='merge-files-test-')
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self._old_cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._old_cwd)

    def run_cli(self, *args):
        """Call main() in-process; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()


class HelperFunctionsTest(TempDirTestCase):

    def test_binary_detection_looks_at_the_first_kibibyte(self):
        text = write('text.txt', b'plain text\n')
        early = write('early.bin', b'ab\x00cd')
        late = write('late.txt', b'a' * 2000 + b'\x00' + b'bbb')
        self.assertFalse(is_binary(text))
        self.assertTrue(is_binary(early))
        self.assertFalse(is_binary(late))  # the NUL is beyond the probe window
        # Unreadable files count as binary so that they are skipped.
        self.assertTrue(is_binary(self.tmp / 'missing.txt'))

    def test_matches_filters_is_or_semantics_on_file_names(self):
        self.assertTrue(matches_filters('anything.xyz', []))
        self.assertTrue(matches_filters('a.py', ['*.py', '*.md']))
        self.assertFalse(matches_filters('a.txt', ['*.py', '*.md']))
        self.assertFalse(matches_filters('src.py', ['src/*.py']))  # names only

    def test_load_ignore_file_keeps_patterns_only(self):
        ignore = write('.mergeignore', '# comment\n\nnode_modules\n  *.min.js  \n')
        self.assertEqual(load_ignore_file(str(ignore)), ['node_modules', '*.min.js'])

    def test_is_ignored_matches_the_name_or_any_parent_segment(self):
        self.assertTrue(is_ignored('a/node_modules/x.js', 'x.js', ['node_modules']))
        self.assertTrue(is_ignored('a/b.min.js', 'b.min.js', ['*.min.js']))
        self.assertFalse(is_ignored('a/b.js', 'b.js', ['*.min.js', 'node_modules']))

    def test_is_ignored_path_pattern_is_relative_to_the_input_root(self):
        patterns = ['docs/generated']
        self.assertTrue(is_ignored('docs/generated', 'generated', patterns, is_dir=True))
        self.assertTrue(is_ignored('docs/generated/x.md', 'x.md', ['docs/generated/*']))
        self.assertFalse(is_ignored('pkg/docs/generated/x.md', 'x.md', patterns))

    def test_is_ignored_trailing_slash_applies_to_directories_only(self):
        self.assertTrue(is_ignored('build', 'build', ['build/'], is_dir=True))
        self.assertTrue(is_ignored('a/build', 'build', ['build/'], is_dir=True))
        self.assertFalse(is_ignored('build', 'build', ['build/']))  # a file named "build"
        self.assertFalse(is_ignored('a/b', 'b', ['', '/', '   '], is_dir=True))

    def test_parse_size_accepts_numbers_with_binary_units(self):
        kib = 1024
        self.assertEqual(parse_size('1024'), 1024)
        self.assertEqual(parse_size('500KB'), 500 * kib)
        self.assertEqual(parse_size('39MB'), 39 * kib ** 2)
        self.assertEqual(parse_size('1.5GB'), int(1.5 * kib ** 3))
        self.assertEqual(parse_size('2 kb'), 2 * kib)  # case and blanks are tolerated
        self.assertEqual(parse_size('1 TB'), kib ** 4)

    def test_parse_size_rejects_unusable_values(self):
        for bad in ('0', '-1', 'abc', '1XB', '1.2.3MB', ''):
            with self.assertRaises(ValueError, msg=bad):
                parse_size(bad)

    def test_input_roots_accepts_a_path_or_a_sequence(self):
        one = write('one/x', 'x').parent
        two = write('two/y', 'y').parent
        self.assertEqual(_input_roots(str(one)), [one.resolve()])
        self.assertEqual(_input_roots([one, two, one]), [one.resolve(), two.resolve()])
        self.assertEqual(_input_roots([]), [Path('.').resolve()])
        with self.assertRaises(ValueError):
            _input_roots('missing')

    def test_root_labels_are_widened_until_unambiguous(self):
        one = write('one/svc/a', 'a').parent
        two = write('two/svc/b', 'b').parent
        self.assertEqual(_root_labels([one.resolve()]), ['svc'])
        self.assertEqual(_root_labels([one.resolve(), two.resolve()]),
                         ['one/svc', 'two/svc'])


class SplitFileWriterTest(TempDirTestCase):

    def parts(self, name='out.txt'):
        stem, suffix = Path(name).stem, Path(name).suffix
        return sorted(self.tmp.glob(stem + '_[0-9][0-9][0-9]' + suffix))

    def test_without_a_limit_it_writes_one_file_verbatim(self):
        writer = SplitFileWriter('nested/dir/out.txt')  # parents are created
        writer.write_bytes(b'  a\n')
        writer.write_bytes(b'\tb  ')
        writer.close()
        self.assertEqual((self.tmp / 'nested/dir/out.txt').read_bytes(), b'  a\n\tb  ')
        self.assertEqual(writer.files_written,
                         [(self.tmp / 'nested/dir/out.txt').resolve()])

    def test_parts_respect_the_limit_and_join_losslessly(self):
        data = (('word ' * 7 + '\n') * 60).encode('utf-8')
        writer = SplitFileWriter('out.txt', max_size=100)
        writer.write_bytes(data)
        writer.close()
        parts = self.parts()
        self.assertGreater(len(parts), 1)
        self.assertLessEqual(max(part.stat().st_size for part in parts), 100)
        self.assertEqual(b''.join(part.read_bytes() for part in parts), data)
        self.assertFalse((self.tmp / 'out.txt').exists())

    def test_never_splits_a_multibyte_character(self):
        emoji = '\U0001F600' * 50  # four bytes per character, no whitespace
        writer = SplitFileWriter('out.txt', max_size=100)
        writer.write_bytes(emoji.encode('utf-8'))
        writer.close()
        self.assertEqual([part.stat().st_size for part in self.parts()], [100, 100])
        self.assertEqual(''.join(part.read_text(encoding='utf-8')
                                 for part in self.parts()), emoji)

    def test_limit_smaller_than_one_character_is_an_error(self):
        writer = SplitFileWriter('out.txt', max_size=3)
        with self.assertRaises(ValueError):
            writer.write_bytes('\U0001F600'.encode('utf-8'))
        writer.close()

    def test_is_output_file_recognizes_the_output_and_its_parts(self):
        writer = SplitFileWriter('out/deploy/bundle.txt')
        folder = self.tmp / 'out/deploy'
        for name in ('bundle.txt', 'bundle_001.txt', 'bundle_12.txt'):
            self.assertTrue(writer.is_output_file(folder / name), name)
        for name in ('bundle.txt.bak', 'other_001.txt'):
            self.assertFalse(writer.is_output_file(folder / name), name)
        self.assertFalse(writer.is_output_file(self.tmp / 'bundle_001.txt'))


class CommandLineTest(TempDirTestCase):

    def output(self, name='all_merged.txt'):
        return (self.tmp / name).read_bytes()

    def headers(self, name='all_merged.txt'):
        text = self.output(name).decode('utf-8')
        return [line[len('File: '):] for line in text.splitlines()
                if line.startswith('File: ')]

    def test_merges_every_text_file_below_the_root(self):
        write('src/main.py', 'print(1)\n')
        write('src/pkg/mod.py', 'x = 2\n')
        write('src/README.md', '# Title\n')
        code, _, err = self.run_cli('src', '-o', 'bundle.txt')
        self.assertEqual(code, 0, err)
        # Files of a directory come first (sorted), then its subdirectories.
        self.assertEqual(self.headers('bundle.txt'),
                         ['README.md', 'main.py', 'pkg/mod.py'])
        self.assertIn(b'\n' + RULE + b'\nFile: main.py\n' + RULE + b'\n\nprint(1)\n',
                      self.output('bundle.txt'))

    def test_skips_binary_and_hidden_entries(self):
        write('src/keep.txt', 'keep\n')
        write('src/drop.bin', b'\x00\x01\x02')
        write('src/.env', 'SECRET=1\n')
        write('src/.hidden/note.txt', 'hidden\n')
        code, out, _ = self.run_cli('src')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['keep.txt'])
        self.assertIn('Files skipped     : 2', out)  # .env and drop.bin

    def test_include_hidden(self):
        write('src/.env.example', 'A=1\n')
        write('src/.config/settings.json', '{}\n')
        write('src/visible.txt', 'v\n')
        code, _, err = self.run_cli('src', '--include-hidden')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.headers(),
                         ['.env.example', 'visible.txt', '.config/settings.json'])

    def test_filter_selects_by_file_name(self):
        write('src/a.py', 'a\n')
        write('src/b.md', 'b\n')
        write('src/notes.txt', 'c\n')
        code, _, _ = self.run_cli('src', '-f', '*.py', '-f', '*.md')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['a.py', 'b.md'])

    def test_source_files_preset_is_combined_with_filters(self):
        write('src/app.py', 'a\n')
        write('src/schema.sql', 'b\n')
        write('src/notes.special', 'c\n')
        write('src/data.dat', 'd\n')  # in neither the preset nor -f
        code, _, _ = self.run_cli('src', '--source-files', '-f', '*.special')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['app.py', 'notes.special', 'schema.sql'])

    def test_ignore_patterns_prune_directories_and_files(self):
        write('src/node_modules/lib/index.js', 'x\n')
        write('src/app.min.js', 'x\n')
        write('src/docs/generated/x.md', 'x\n')
        write('src/app.js', 'keep\n')
        write('src/docs/guide.md', 'keep\n')
        code, _, _ = self.run_cli('src', '-i', 'node_modules', '-i', '*.min.js',
                                  '-i', 'docs/generated')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['app.js', 'docs/guide.md'])

    def test_ignore_file_adds_patterns(self):
        write('.mergeignore', '# dependencies\nnode_modules\n\n*.min.js\n')
        write('src/node_modules/lib/index.js', 'x\n')
        write('src/app.min.js', 'x\n')
        write('src/app.js', 'keep\n')
        code, _, _ = self.run_cli('src', '--ignore-file', '.mergeignore')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['app.js'])

    def test_single_root_has_plain_headers_multiple_roots_are_labelled(self):
        write('one/svc/a.py', 'a\n')
        write('two/svc/b.py', 'b\n')
        code, _, _ = self.run_cli('one/svc', '-o', 'one.txt')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers('one.txt'), ['a.py'])
        code, _, _ = self.run_cli('one/svc', 'two/svc', '-o', 'both.txt')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers('both.txt'), ['one/svc/a.py', 'two/svc/b.py'])

    def test_overlapping_roots_merge_each_file_once(self):
        write('proj/lib/x.py', 'x\n')
        code, out, _ = self.run_cli('proj', 'proj/lib', '-v')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['proj/lib/x.py'])  # found via the first root
        self.assertIn('Duplicates omitted: 1', out)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'symbolic links are unsupported')
    def test_symlinked_files_are_deduplicated_and_directory_links_not_followed(self):
        write('proj/lib/x.py', 'x\n')
        os.symlink(self.tmp / 'proj/lib/x.py', self.tmp / 'proj/alias.py')
        os.symlink(self.tmp / 'proj/lib', self.tmp / 'proj/liblink')
        code, out, _ = self.run_cli('proj', '-v')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers(), ['alias.py'])  # first name in walk order
        self.assertIn('Duplicates omitted: 1', out)
        self.assertNotIn('liblink', out)

    def test_output_files_inside_the_input_tree_are_not_merged(self):
        write('src/a.txt', 'a\n')
        write('src/all_merged_001.txt', 'old part\n')
        code, _, _ = self.run_cli('src', '-o', 'src/all_merged.txt')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers('src/all_merged.txt'), ['a.txt'])

    def test_content_is_normalized(self):
        write('src/crlf.txt', b'one\r\ntwo\r\n')
        write('src/latin1.txt', b'caf\xe9\n')
        write('src/no-newline.txt', b'end')
        code, _, _ = self.run_cli('src')
        self.assertEqual(code, 0)
        blob = self.output()
        self.assertNotIn(b'\r', blob)  # line endings become LF
        self.assertIn('caf\ufffd'.encode('utf-8'), blob)  # invalid UTF-8 -> U+FFFD
        self.assertTrue(blob.endswith(b'\n\nend\n'))  # trailing newline added

    def test_max_size_splits_the_output_into_limited_parts(self):
        write('src/a.txt', ('word ' * 50 + '\n') * 40)
        write('src/b.txt', ('other ' * 50 + '\n') * 40)
        code, _, err = self.run_cli('src', '-o', 'out/bundle.txt')
        self.assertEqual(code, 0, err)
        single = (self.tmp / 'out/bundle.txt').read_bytes()
        (self.tmp / 'out/bundle.txt').unlink()
        code, out, _ = self.run_cli('src', '-o', 'out/bundle.txt', '--max-size', '1KB')
        parts = sorted((self.tmp / 'out').glob('bundle_*.txt'))
        self.assertEqual(code, 0)
        self.assertGreater(len(parts), 1)
        self.assertEqual([part.name for part in parts],
                         ['bundle_%03d.txt' % n for n in range(1, len(parts) + 1)])
        self.assertTrue(all(part.stat().st_size <= 1024 for part in parts))
        self.assertEqual(b''.join(part.read_bytes() for part in parts), single)
        self.assertFalse((self.tmp / 'out/bundle.txt').exists())
        self.assertIn('bundle_001.txt', out)  # the summary lists every part

    def test_nothing_matched_creates_no_output(self):
        write('src/a.txt', 'a\n')
        code, out, _ = self.run_cli('src', '-f', '*.zzz')
        self.assertEqual(code, 0)
        self.assertFalse((self.tmp / 'all_merged.txt').exists())
        self.assertIn('No matching files; no output created.', out)

    def test_invalid_input_directory_fails(self):
        code, _, err = self.run_cli('does-not-exist')
        self.assertEqual(code, 1)
        self.assertIn('Not a valid input directory: does-not-exist', err)

    def test_unwritable_output_is_an_error(self):
        write('src/a.txt', 'a\n')
        write('out/nested.txt', 'makes "out" a directory\n')
        code, out, err = self.run_cli('src', '-o', 'out')
        self.assertEqual(code, 1)
        self.assertIn('Error during merge: Cannot write output file', err)
        self.assertNotIn('Warning: skipping', err)  # the input files are fine
        self.assertNotIn('Merge complete', out)
        code, _, err = self.run_cli('src', '-o', 'out', '-q')
        self.assertEqual(code, 1)
        self.assertIn('Error during merge', err)  # quiet mode still reports it

    def test_unusable_option_values_are_usage_errors(self):
        write('src/a.txt', 'a\n')
        for args in (['src', '--max-size', '1XB'], ['src', '--max-size', '0'],
                     ['.', '--ignore-file', 'missing.ignore'], ['-v', '-q']):
            with self.subTest(args=args):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
                    main(args)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn('error:', err.getvalue())
        self.assertFalse((self.tmp / 'all_merged.txt').exists())

    def test_quiet_prints_nothing_on_success(self):
        write('src/a.txt', 'a\n')
        self.assertEqual(self.run_cli('src', '-q'), (0, '', ''))
        self.assertEqual(self.headers(), ['a.txt'])

    def test_verbose_reports_what_happened_to_each_file(self):
        write('src/a.txt', 'a\n')
        write('src/b.txt', b'\x00')  # passes the filter, fails the binary check
        write('src/c.log', 'c\n')
        write('src/skipped.txt', 'd\n')
        code, out, _ = self.run_cli('src', '-f', '*.txt', '-i', 'skipped.txt', '-v')
        self.assertEqual(code, 0)
        for tag in ('[merged]', '[binary]', '[filtered]', '[ignored]'):
            self.assertEqual(out.count(tag), 1, tag)
        self.assertIn('Duplicates omitted: 0', out)

    def test_options_may_come_before_or_after_the_roots(self):
        write('a/x.txt', 'x\n')
        write('b/y.txt', 'y\n')
        code, _, _ = self.run_cli('-f', '*.txt', 'a', 'b', '-o', 'bundle.txt')
        self.assertEqual(code, 0)
        self.assertEqual(self.headers('bundle.txt'), ['a/x.txt', 'b/y.txt'])

    def test_version_and_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            main(['--version'])
        self.assertEqual(stop.exception.code, 0)
        self.assertIn(merge_files.__version__, out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            main(['--help'])
        self.assertEqual(stop.exception.code, 0)
        self.assertIn('--source-files', out.getvalue())

    def test_merge_files_is_usable_as_a_python_function(self):
        write('src/a.txt', 'a\n')
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            self.assertTrue(merge_files.merge_files('src', 'result.txt', quiet=True))
            self.assertFalse(merge_files.merge_files('missing', 'result.txt',
                                                     quiet=True))
        self.assertEqual(self.headers('result.txt'), ['a.txt'])
        self.assertIn('Error: Not a valid input directory: missing', err.getvalue())


if __name__ == '__main__':
    unittest.main()
