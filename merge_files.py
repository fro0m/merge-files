#!/usr/bin/env python3
r"""Merge text and source files from one or more input directories.

Usage
-----
    python merge_files.py [INPUT_DIR ...] [-o OUTPUT_FILE] [-f GLOB ...]
        [--source-files] [-i GLOB ...] [--ignore-file FILE]
        [--max-size SIZE] [--include-hidden] [-v | -q]

    # The same command is installed as "merge-files" by pip, pipx and uv.
    merge-files [INPUT_DIR ...] [the same options]

Examples
--------
    # Default behavior: merge all non-binary files in the current directory.
    python merge_files.py

    # Merge two directories with explicit extension filters.
    python merge_files.py ./backend ./frontend -f '*.py' -f '*.ts' \
        -o selected_sources.txt

    # Full example: merge several separate applications and shared libraries,
    # selecting common source, documentation, schema and configuration files.
    # Paths can be relative or absolute, and options may precede the paths.
    python merge_files.py \
        ./services/api \
        ./apps/mobile \
        ./apps/admin-dashboard \
        ./apps/web \
        ./packages/shared \
        --source-files \
        -f '*.custom' \
        --max-size 39MB \
        -o all_merged.txt \
        -i 'node_modules*' \
        -i '.git' -i '__pycache__' -i '.venv' -i 'venv' \
        -i 'vendor' -i 'third_party' \
        -i 'build' -i 'dist' -i 'target' -i 'coverage' \
        -i 'playwright-report' -i '*test-results*' \
        -i '*.min.js'

    # Absolute paths work as well, and options may also follow the paths.
    python merge_files.py \
        ~/code/backend/ \
        ~/code/frontend/ \
        --source-files \
        -i 'node_modules*' \
        -i site-packages -i venv \
        -i vendor -i third_party -i external \
        -i build -i dist -i out-tsc -i target \
        -i coverage -i __pycache__ \
        -i '*test-results*' -i playwright-report \
        -i '*.min.js' \
        --max-size 39MB \
        -o all_merged.txt

    # The preset includes C/C++, C#, Java, Kotlin, Swift, Go, Rust, Ruby,
    # Elixir, Scala, SQL, Qt/QML, web code, scripts and many more.
    # Do not repeat those extensions using -f: use -f only for extras.
    # Add more filename globs to the built-in source-file selection.
    python merge_files.py ./project-a ./project-b --source-files \
        -f '*.special' -o source_bundle.txt

Without --source-files or -f, every non-binary file is considered. With
--source-files, the built-in pattern list and any -f patterns are combined
(OR semantics). All filename patterns use fnmatch and match the filename, not
its parent directory. Hidden files and directories are skipped by default.

Each output header identifies the source directory when multiple roots are
provided. Overlapping inputs and symbolic-link aliases are de-duplicated.
Ignore patterns are evaluated relative to each input directory. Directory
symlinks are not traversed; symbolic links to regular files are supported.

A --max-size value (e.g. 39MB, 500KB) strictly limits each output part.
The output preserves whitespace and UTF-8 characters across part boundaries.
Review merged code and configuration before sharing: source files may contain
credentials or other sensitive information.
"""

import argparse
import fnmatch
import os
import re
import sys
from pathlib import Path

__version__ = '0.1.0'


# Language-agnostic selection of common source code, UI templates, schemas,
# tests, configuration, build/deployment scripts, documentation and diagrams.
# Original language filters remain covered by this optional preset.
SOURCE_FILE_PATTERNS = (
    # C, C++, Objective-C, CUDA, assembly and Qt
    '*.c', '*.cc', '*.cpp', '*.cxx', '*.c++',
    '*.h', '*.hh', '*.hpp', '*.hxx', '*.ipp',
    '*.tpp', '*.inl', '*.ixx', '*.cppm', '*.cuh',
    '*.cu', '*.m', '*.mm', '*.s', '*.S',
    '*.asm', '*.inc', '*.qml', '*.qrc', '*.ui',
    '*.pro', '*.pri', '*.prf', '*.qbs', '*.qss',
    '*.qmldir', '*.qmltypes',
    # JVM, .NET and Apple applications
    '*.java', '*.kt', '*.kts', '*.scala', '*.sc',
    '*.scm', '*.groovy', '*.swift', '*.cs', '*.csx',
    '*.fs', '*.fsi', '*.fsx', '*.vb', '*.razor',
    '*.cshtml', '*.vbhtml', '*.xaml', '*.axaml', '*.csproj',
    '*.fsproj', '*.vbproj', '*.sln', '*.slnx', '*.props',
    '*.targets', '*.vcxproj',
    # Web, frontend, server and template languages
    '*.js', '*.jsx', '*.mjs', '*.cjs', '*.ts',
    '*.tsx', '*.mts', '*.cts', '*.vue', '*.svelte',
    '*.astro', '*.html', '*.htm', '*.css', '*.scss',
    '*.sass', '*.less', '*.styl', '*.svg', '*.php',
    '*.blade.php', '*.twig', '*.mustache', '*.jinja', '*.jinja2',
    '*.j2', '*.hbs', '*.handlebars', '*.ejs', '*.pug',
    '*.liquid',
    # Common scripting, systems and functional languages
    '*.py', '*.pyi', '*.pyx', '*.pxd', '*.pxi',
    '*.go', '*.rs', '*.ron', '*.rb', '*.rake',
    '*.gemspec', '*.erb', '*.pl', '*.pm', '*.t',
    '*.lua', '*.dart', '*.zig', '*.nim', '*.nims',
    '*.cr', '*.ex', '*.exs', '*.erl', '*.hrl',
    '*.clj', '*.cljs', '*.cljc', '*.edn', '*.hs',
    '*.lhs', '*.ml', '*.mli', '*.elm', '*.jl',
    '*.r', '*.R', '*.rmd', '*.Rmd', '*.ipynb',
    '*.sh', '*.bash', '*.zsh', '*.fish', '*.nu',
    '*.ps1', '*.psm1', '*.psd1', '*.bat', '*.cmd',
    '*.awk', '*.sed', '*.tcl', '*.tk',
    # Scientific, legacy and specialized languages
    '*.f', '*.for', '*.f77', '*.f90', '*.f95',
    '*.f03', '*.f08', '*.cob', '*.cbl', '*.cpy',
    '*.pas', '*.pp', '*.dpr', '*.adb', '*.ads',
    '*.lisp', '*.lsp', '*.el', '*.cl', '*.prolog',
    '*.plg', '*.p', '*.abap', '*.apex', '*.cls',
    '*.trigger',
    # Game scripting, GPU shaders and hardware description languages
    '*.gd', '*.gdshader', '*.shader', '*.compute', '*.glsl',
    '*.vert', '*.frag', '*.geom', '*.tesc', '*.tese',
    '*.comp', '*.hlsl', '*.hlsli', '*.fx', '*.fxh',
    '*.metal', '*.wgsl', '*.usf', '*.ush', '*.v',
    '*.vh', '*.sv', '*.svh', '*.vhd', '*.vhdl',
    '*.svhdl', '*.sol', '*.vy', '*.move',
    # Database, interfaces, data models and policy
    '*.sql', '*.psql', '*.pgsql', '*.graphql', '*.gql',
    '*.proto', '*.prisma', '*.thrift', '*.fbs', '*.capnp',
    '*.avsc', '*.xsd', '*.wsdl', '*.xsl', '*.xslt',
    '*.json', '*.jsonc', '*.json5', '*.yaml', '*.yml',
    '*.xml', '*.toml', '*.ini', '*.cfg', '*.conf',
    '*.config', '*.properties', '*.env.example', '*.env.sample', '*.rego',
    '*.cue', '*.dhall',
    # Build systems, deployment and test automation
    '*.cmake', '*.mk', '*.make', '*.gradle', '*.nix',
    '*.bzl', '*.bazel', '*.buck', '*.tf', '*.tfvars',
    '*.hcl', '*.feature', '*.robot', '*.http', '*.rest',
    '*.in', '*.dockerfile', 'Dockerfile', 'Dockerfile.*', 'Containerfile',
    'Containerfile.*', 'Makefile', 'GNUmakefile', 'CMakeLists.txt', 'Jenkinsfile',
    'Procfile', 'Vagrantfile', 'Gemfile', 'Rakefile', 'Taskfile',
    'Taskfile.*', 'BUILD', 'BUILD.bazel', 'WORKSPACE', 'WORKSPACE.bazel',
    'MODULE.bazel', 'Justfile', 'justfile', 'Tiltfile', 'meson.build',
    'meson_options.txt', 'SConstruct', 'SConscript', 'go.mod', 'go.sum',
    'Cargo.toml', 'Cargo.lock', 'pyproject.toml', 'Pipfile', 'Pipfile.lock',
    'requirements.txt', 'setup.cfg', 'setup.py',
    # Documentation, diagrams, specifications and coding instructions
    '*.md', '*.mdx', '*.mdc', '*.rst', '*.adoc',
    '*.asciidoc', '*.puml', '*.plantuml', '*.mermaid', '*.mmd',
    '*.dot', '*.gv', '*.rules', '*.code-workspace',
)


def is_binary(file_path, sample_size=1024):
    """Return True for unreadable files or files containing NUL bytes."""
    try:
        with open(file_path, 'rb') as stream:
            return b'\x00' in stream.read(sample_size)
    except OSError:
        return True


def matches_filters(filename, filters):
    """Match globs against file names, as in the original script."""
    return not filters or any(fnmatch.fnmatch(filename, pat) for pat in filters)


def load_ignore_file(ignore_file_path):
    """Load one glob-style ignore pattern per line (comments start with #)."""
    with open(ignore_file_path, 'r', encoding='utf-8') as file:
        return [line.strip() for line in file
                if line.strip() and not line.lstrip().startswith('#')]


def is_ignored(rel_path_str, name, ignore_patterns, is_dir=False):
    """Match path-qualified patterns relative to a root; otherwise any segment."""
    segments = str(rel_path_str).replace('\\', '/').split('/')
    for raw_pattern in ignore_patterns:
        raw_pattern = raw_pattern.strip().replace('\\', '/')
        if raw_pattern.endswith('/') and not is_dir:
            # Directory-only patterns also work when the walker prunes a dir.
            continue
        pattern = raw_pattern.rstrip('/')
        if not pattern:
            continue
        if '/' in pattern:
            if fnmatch.fnmatch('/'.join(segments), pattern):
                return True
        elif fnmatch.fnmatch(name, pattern) or any(
                fnmatch.fnmatch(part, pattern) for part in segments[:-1]):
            return True
    return False


def parse_size(size_str):
    """Parse decimal values with binary KB/MB/GB/TB multipliers."""
    match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([A-Za-z]*)', size_str.strip())
    if not match:
        raise ValueError(f"Invalid size format: {size_str!r}; use 39MB or 1024")
    unit = match.group(2).upper() or 'B'
    units = {'B': 1, 'KB': 1024, 'MB': 1024 ** 2,
             'GB': 1024 ** 3, 'TB': 1024 ** 4}
    if unit not in units:
        raise ValueError(f"Unsupported size unit: {unit!r}")
    result = int(float(match.group(1)) * units[unit])
    if result <= 0:
        raise ValueError('--max-size must be positive')
    return result


class OutputError(Exception):
    """The output file could not be created or written."""


class SplitFileWriter:
    """Write contiguous UTF-8 bytes to a single file or strict size-limited parts."""

    def __init__(self, output_path, max_size=None):
        self.output_path = Path(output_path).resolve()
        self.max_size = max_size
        self._current_file = None
        self._current_size = 0
        self._file_number = 0
        self.files_written = []

    def _get_split_path(self, number):
        return self.output_path.with_name(
            f'{self.output_path.stem}_{number:03d}{self.output_path.suffix}')

    def _open_new_file(self):
        if self._current_file is not None:
            self._current_file.close()
        self._file_number += 1
        path = (self._get_split_path(self._file_number)
                if self.max_size is not None else self.output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._current_file = open(path, 'wb')
        self._current_size = 0
        self.files_written.append(path)

    @staticmethod
    def _get_safe_byte_limit(data_bytes, max_bytes):
        """Find the greatest valid UTF-8 boundary <= max_bytes."""
        cut = min(len(data_bytes), max_bytes)
        if cut == len(data_bytes):
            return cut
        # data_bytes[cut] must be a starting byte, not a continuation byte.
        while cut and (data_bytes[cut] & 0xC0) == 0x80:
            cut -= 1
        return cut

    def write_bytes(self, data, split_at_whitespace=True):
        """Never discard whitespace or split UTF-8 codepoints."""
        if not data:
            return
        if self._current_file is None:
            self._open_new_file()
        if self.max_size is None:
            self._current_file.write(data)
            self._current_size += len(data)
            return

        pos = 0
        while pos < len(data):
            room = self.max_size - self._current_size
            if room == 0:
                self._open_new_file()
                room = self.max_size

            remaining = data[pos:]
            if len(remaining) <= room:
                self._current_file.write(remaining)
                self._current_size += len(remaining)
                break

            # Choose a boundary no larger than room. Data is always UTF-8.
            cut = self._get_safe_byte_limit(remaining, room)
            if split_at_whitespace and cut > 0:
                prefix = remaining[:cut]
                last_sep = max(prefix.rfind(sep) for sep in
                               (b' ', b'\t', b'\n', b'\r', b'\f', b'\v'))
                if last_sep >= 0:
                    cut = last_sep + 1  # INCLUDE the separator (lossless)
            if cut == 0:
                # A multibyte char won't fit the rest of the current part.
                if self._current_size:
                    self._open_new_file()
                    continue
                raise ValueError(
                    '--max-size is too small to fit a UTF-8 character')

            self._current_file.write(remaining[:cut])
            self._current_size += cut
            pos += cut
            self._open_new_file()

    def close(self):
        if self._current_file is not None:
            self._current_file.close()
            self._current_file = None

    def is_output_file(self, file_path):
        """Exclude current or previously numbered output files from input."""
        try:
            path = Path(file_path).resolve()
        except OSError:
            return False
        if path == self.output_path:
            return True
        if path.parent != self.output_path.parent:
            return False
        return bool(re.fullmatch(
            re.escape(self.output_path.stem) + r'_\d+' +
            re.escape(self.output_path.suffix), path.name))


def _input_roots(directory):
    """Accept a single str/Path or a sequence; remove duplicate roots."""
    candidates = ([directory] if isinstance(directory, (str, os.PathLike))
                  else list(directory))
    if not candidates:
        candidates = ['.']
    roots = []
    for item in candidates:
        root = Path(item).resolve()
        if not root.is_dir():
            raise ValueError(f'Not a valid input directory: {item}')
        if root not in roots:
            roots.append(root)
    return roots


def _root_labels(roots):
    """Give each root a stable short, unambiguous label for output headers."""
    depth = [1] * len(roots)
    while True:
        labels = [('/'.join(root.parts[-d:]).lstrip('/') or 'root')
                  for root, d in zip(roots, depth)]
        duplicates = {label for label in labels if labels.count(label) > 1}
        if not duplicates:
            return labels
        for i, label in enumerate(labels):
            if label in duplicates:
                if depth[i] >= len(roots[i].parts):
                    raise ValueError('Could not disambiguate input roots')
                depth[i] += 1


def merge_files(directory, output_file, filters=None, verbose=False, quiet=False,
                max_size=None, include_hidden=False, ignore_patterns=None,
                source_files=False):
    """Merge one or more roots; the single-root API remains compatible."""
    try:
        roots = _input_roots(directory)
        if max_size is not None and max_size <= 0:
            raise ValueError('--max-size must be positive')
        root_labels = _root_labels(roots)
    except (ValueError, OSError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return False

    patterns = list(filters or [])
    if source_files:
        patterns = list(dict.fromkeys([*SOURCE_FILE_PATTERNS, *patterns]))
    ignore_patterns = list(dict.fromkeys(ignore_patterns or []))
    writer = SplitFileWriter(output_file, max_size)
    merged_count, skipped_count, duplicate_count = 0, 0, 0
    seen_files = set()

    def write_output(data, split_at_whitespace=True):
        """Report output failures as merge errors, not as skipped input files."""
        try:
            writer.write_bytes(data, split_at_whitespace)
        except OSError as exc:
            raise OutputError(f'Cannot write output file: {exc}') from exc

    try:
        for directory_root, root_label in zip(roots, root_labels):
            if not quiet:
                print(f'Scanning: {directory_root}')
            for current_dir, dirs, files in os.walk(directory_root, followlinks=False):
                dirs.sort()
                files.sort()
                kept_dirs = []
                for dirname in dirs:
                    directory_path = Path(current_dir) / dirname
                    relative = directory_path.relative_to(directory_root).as_posix()
                    if not include_hidden and dirname.startswith('.'):
                        continue
                    if is_ignored(relative, dirname, ignore_patterns, is_dir=True):
                        if verbose and not quiet:
                            print(f'  [ignored dir] {directory_path}')
                        continue
                    kept_dirs.append(dirname)
                dirs[:] = kept_dirs

                for filename in files:
                    path = Path(current_dir) / filename
                    if not include_hidden and filename.startswith('.'):
                        skipped_count += 1
                        continue
                    if writer.is_output_file(path):
                        continue
                    relative = path.relative_to(directory_root).as_posix()
                    if is_ignored(relative, filename, ignore_patterns):
                        skipped_count += 1
                        if verbose and not quiet:
                            print(f'  [ignored]  {path}')
                        continue
                    if not matches_filters(filename, patterns):
                        skipped_count += 1
                        if verbose and not quiet:
                            print(f'  [filtered] {path}')
                        continue
                    canonical = path.resolve()
                    if canonical in seen_files:
                        duplicate_count += 1
                        if verbose and not quiet:
                            print(f'  [duplicate] {path}')
                        continue
                    if is_binary(path):
                        skipped_count += 1
                        if verbose and not quiet:
                            print(f'  [binary]   {path}')
                        continue

                    try:
                        # Open before writing a header, to avoid a misleading
                        # empty header on files that cannot be opened.
                        with open(path, 'r', encoding='utf-8', errors='replace') as source:
                            location = (f'{root_label}/{relative}'
                                        if len(roots) > 1 else relative)
                            header = (f'\n{"=" * 80}\nFile: {location}\n'
                                      f'{"=" * 80}\n\n')
                            write_output(header.encode('utf-8'),
                                         split_at_whitespace=False)
                            last_char = None
                            while True:
                                chunk = source.read(8192)
                                if not chunk:
                                    break
                                last_char = chunk[-1]
                                write_output(chunk.encode('utf-8'))
                            if last_char != '\n':
                                write_output(b'\n', split_at_whitespace=False)
                        seen_files.add(canonical)
                        merged_count += 1
                        if verbose and not quiet:
                            print(f'  [merged]   {path}')
                    except OSError as exc:
                        skipped_count += 1
                        if not quiet:
                            print(f'Warning: skipping {path}: {exc}', file=sys.stderr)
    except (OSError, ValueError, OutputError) as exc:
        print(f'Error during merge: {exc}', file=sys.stderr)
        return False
    finally:
        writer.close()

    if not quiet:
        print('\nMerge complete.')
        print(f'  Input directories : {len(roots)}')
        print(f'  Files merged      : {merged_count}')
        print(f'  Files skipped     : {skipped_count}')
        print(f'  Duplicates omitted: {duplicate_count}')
        for out in writer.files_written:
            print(f'  {out} ({out.stat().st_size:,} bytes)')
        if not writer.files_written:
            print('  No matching files; no output created.')
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Recursively merge selected text files from multiple roots.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=r'''Examples:
  %(prog)s
      Merge all non-binary files in the current directory.

  %(prog)s ./backend ./frontend -f '*.py' -f '*.ts' -o selected.txt
      Merge matching files from two separate directory trees.

  Full multi-directory example (shell continuation syntax):

    python merge_files.py \
      ./services/api \
      ./apps/mobile \
      ./apps/admin-dashboard \
      ./apps/web \
      ./packages/shared \
      --source-files \
      -f '*.custom' \
      --max-size 39MB \
      -o all_merged.txt \
      -i 'node_modules*' \
      -i '.git' -i '__pycache__' -i '.venv' -i 'venv' \
      -i 'vendor' -i 'third_party' \
      -i 'build' -i 'dist' -i 'target' -i 'coverage' \
      -i 'playwright-report' -i '*test-results*' \
      -i '*.min.js'

  %(prog)s -f '*.py' -f '*.php' ./service-a ./service-b
      Explicit filters, with input directories after the options.

  %(prog)s ./project --ignore-file .mergeignore --include-hidden
      Include hidden files and use additional ignore patterns.

--source-files includes C/C++, C#, Java, Kotlin, Swift, Go, Rust, Ruby, Scala,
Elixir, Qt/QML, shaders, SQL, web applications, tests, build files and docs.
Any -f patterns add NEW filename globs (OR semantics); avoid repeating those
already in the preset. Without --source-files or -f, all non-binary
files are considered.
''')
    parser.add_argument('input_dirs', nargs='*', default=['.'], metavar='INPUT_DIR',
                        help='One or more input roots (default: current directory).')
    parser.add_argument('-o', '--output', default='all_merged.txt',
                        metavar='OUTPUT_FILE', help='Output path (cwd-relative).')
    parser.add_argument('-f', '--filter', action='append', default=[],
                        metavar='PATTERN',
                        help='Include filename glob; repeatable. Matches names, not paths.')
    parser.add_argument('--source-files', action='store_true',
                        help='Select common source, test, UI, schema, build, '
                             'configuration and documentation files. Extends -f patterns.')
    parser.add_argument('-i', '--ignore', action='append', default=[],
                        metavar='PATTERN',
                        help='Exclude name/segment glob or root-relative path glob; '
                             'repeatable. Directories are pruned.')
    parser.add_argument('--ignore-file', metavar='FILE',
                        help='Read ignore globs from a text file (# comments).')
    parser.add_argument('--max-size', metavar='SIZE',
                        help='Strict byte limit per output: e.g. 39MB, 500KB, 1024.')
    parser.add_argument('--include-hidden', action='store_true',
                        help='Scan hidden files/dirs (normally skipped).')
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument('-v', '--verbose', action='store_true',
                           help='Print every file processed or skipped.')
    verbosity.add_argument('-q', '--quiet', action='store_true',
                           help='Only print errors.')
    parser.add_argument('--version', action='version',
                        version=f'%(prog)s {__version__}')

    # parse_intermixed_args permits the previous -f ... -i ... ROOT syntax.
    if hasattr(parser, 'parse_intermixed_args'):
        args = parser.parse_intermixed_args(argv)
    else:
        args = parser.parse_args(argv)

    try:
        max_size = parse_size(args.max_size) if args.max_size else None
        ignores = list(args.ignore)
        if args.ignore_file:
            ignores.extend(load_ignore_file(args.ignore_file))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

    success = merge_files(
        directory=args.input_dirs,
        output_file=args.output,
        filters=args.filter,
        verbose=args.verbose,
        quiet=args.quiet,
        max_size=max_size,
        include_hidden=args.include_hidden,
        ignore_patterns=ignores,
        source_files=args.source_files,
    )
    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())
