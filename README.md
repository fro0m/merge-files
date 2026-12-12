# merge-files

Merge the text and source files of one or more directory trees into a single output file — for handing a codebase to a reviewer, attaching it to a ticket, or feeding it to a tool that takes one file. Select files by glob or with a built-in source-code preset, exclude what you do not need, and cap the size of each output when the result has to stay under a limit.

Zero external dependencies (Python 3.8+ standard library only). Runs as a plain script or as an installed `merge-files` command.

## Features

- **Many roots, one bundle** — any number of input directories in one run; every file is preceded by a header with its path.
- **Three ways to select files** — every non-binary file (default), filename globs (`-f`), or the built-in source-code preset (`--source-files`).
- **Ignore patterns** — `-i` globs and an optional `--ignore-file`, evaluated relative to each input root; ignored directories are pruned.
- **Strict size limit** — `--max-size` writes numbered parts that never exceed the limit and join back to the unsplit output byte for byte.
- **Safe by default** — hidden entries and binary files are skipped, duplicate paths are merged once, directory symlinks are not followed, and the tool never merges its own output.

## Installation

Nothing to install — the whole tool is one file:

```bash
git clone git@github.com:fro0m/merge-files.git
cd merge-files
python merge_files.py --help
```

Or install the `merge-files` command:

```bash
# pipx or uv tool (isolated environment, recommended)
pipx install git+https://github.com/fro0m/merge-files.git
uv tool install git+https://github.com/fro0m/merge-files.git

# plain pip, for example from a local clone
pip install .
```

If you prefer SSH, use `git+ssh://git@github.com/fro0m/merge-files.git` instead of the HTTPS URL.

## Usage

```text
merge-files [INPUT_DIR ...] [options]
```

Options may be written before or after the input directories.

| Option | Description |
| --- | --- |
| `INPUT_DIR` | One or more input roots (default: current directory). |
| `-o, --output FILE` | Output path, relative to the current directory (default `all_merged.txt`). Missing parent directories are created. |
| `-f, --filter PATTERN` | Include files whose **name** matches the glob; repeatable. |
| `--source-files` | Add the built-in source-file preset to the selection. |
| `-i, --ignore PATTERN` | Exclude matching files and directories; repeatable. |
| `--ignore-file FILE` | Read one ignore pattern per line (`#` starts a comment). |
| `--max-size SIZE` | Strict limit per output file, for example `39MB`, `500KB` or `1024`. |
| `--include-hidden` | Also scan hidden files and directories. |
| `-v, --verbose` | Print every file with the reason it was kept or skipped. |
| `-q, --quiet` | Print errors only. |
| `--version` | Print the version and exit. |
| `-h, --help` | Show help and examples. |

### Examples

```bash
# Everything non-binary in the current directory -> all_merged.txt
merge-files

# Several projects, only source-like files, in parts of at most 39 MB
merge-files ~/code/backend ~/code/frontend \
    --source-files \
    -i 'node_modules*' -i venv -i __pycache__ \
    -i build -i dist -i target \
    -i '*.min.js' \
    --max-size 39MB \
    -o bundle.txt

# Two file types from one tree
merge-files ./src -f '*.py' -f '*.sql' -o python-and-sql.txt

# Find out why a file was left out
merge-files ./src --source-files -v | grep -E '\[(filtered|ignored|binary)\]'
```

## How files are selected

Each file is checked in the order below and left out by the first rule that matches. The tag in brackets is what `-v` prints for it.

1. **Hidden** — files and directories whose name starts with `.` are skipped unless `--include-hidden` is given. Pruned directories are not counted.
2. **The tool's own output** — the output file and its numbered parts (`<name>_001.txt`, …) are never merged, even when they sit inside an input directory.
3. **Ignore** `[ignored]` — `-i` and `--ignore-file` patterns.
4. **Filter** `[filtered]` — `-f` and `--source-files`. Without either, every file passes.
5. **Duplicate** `[duplicate]` — a file that was already merged through another path.
6. **Binary** `[binary]` — a NUL byte in the first 1 KiB, or a file that cannot be opened.

Everything else is `[merged]`.

### Filters: `-f` and `--source-files`

- Patterns use Python's `fnmatch` and are matched against the file **name** only, never against its directory.
- Repeated `-f` options are combined with OR.
- `--source-files` adds a built-in list of 298 filename patterns (see `SOURCE_FILE_PATTERNS` in [`merge_files.py`](merge_files.py)): C, C++, Objective-C, C#, Java, Kotlin, Scala, Swift, Go, Rust, Ruby, PHP, Python, JavaScript, TypeScript, Qt/QML, shaders and hardware description languages, SQL, GraphQL, Protobuf, JSON, YAML, TOML, build files, and documentation.
- `-f` only **adds** to the preset, so there is no need to repeat preset extensions; use `-f` for extras. Files that no preset pattern covers, such as `*.txt`, `*.csv` or extensionless names like `README` and `.gitignore`, need `-f`.
- Matching follows the platform's `fnmatch` behaviour: case-sensitive on Linux and macOS, case-insensitive on Windows.

### Ignore patterns: `-i` and `--ignore-file`

Patterns are evaluated relative to each input root, so the root's own name is never matched.

- **Without a `/`** the pattern matches the file's name or the name of any directory above it. `-i node_modules` drops every `node_modules` directory and everything below it.
- **With a `/`** the pattern is matched against the whole path relative to the input root: `-i docs/generated`.
- **With a trailing `/`** the pattern applies to directories only: `-i build/` ignores the directory `build` but keeps a file named `build`.
- `*` also matches across `/`, so `docs/*/draft` matches `docs/a/b/draft` as well.
- An ignored directory is pruned: nothing below it is visited.

`--ignore-file` takes a text file with one pattern per line; blank lines and lines starting with `#` are ignored.

### Hidden entries

`--include-hidden` exposes everything that starts with a dot — including `.git`, `.env` and IDE folders. Combine it with narrow `-f` filters or explicit `-i` ignores.

## Output format

Each file is written behind a header:

```text

================================================================================
File: pkg/example.py
================================================================================

<contents of the file>
```

- With one input directory the path is relative to it. With several, the path is prefixed with a root label built from the shortest unique suffix of each root path, for example `one/svc/app.py`.
- A file that does not end with a newline gets one, so the next header always starts on a new line.
- Files are sorted by name within each directory, and subdirectories follow the files of their parent. Input roots are processed in the order given.
- Line endings are normalized to LF. Content is decoded as UTF-8, and bytes that are not valid UTF-8 are replaced with `�` (U+FFFD).

The summary on stdout lists the number of input directories, files merged, files skipped, duplicates omitted, and every output file with its size.

## Size-limited output: `--max-size`

`SIZE` is a number with an optional unit — `B`, `KB`, `MB`, `GB` or `TB`, in any letter case — or a plain number of bytes. Units are binary multiples (`1KB` = 1024 bytes).

- Output goes to `<name>_001.<ext>`, `<name>_002.<ext>`, … next to the `-o` path instead of the path itself.
- Every part is at most `SIZE` bytes.
- File content is cut after whitespace when possible; a header or a long line without whitespace may be cut anywhere.
- A multi-byte character is never split.
- Nothing is lost: `cat bundle_*.txt` is byte-identical to the output of the same run without `--max-size`.

**Older parts are not removed.** A run only overwrites the parts it writes. If it produces fewer parts than an earlier run, the surplus files stay behind, and switching between `--max-size` and a single file leaves the other form on disk. Delete stale `bundle_*.txt` files before relying on a bundle.

## Exit status

| Code | Meaning |
| --- | --- |
| `0` | Finished. Nothing matching is also a success; no output is created then. |
| `1` | An input directory does not exist, `--max-size` is too small to hold one character, or the output file cannot be created or written. |
| `2` | Invalid command line, for example `-v -q` or a malformed `--max-size`. |

## Python API

The module can be used from Python, and `python -m merge_files` works like the script.

```python
from merge_files import merge_files

ok = merge_files(
    ["./backend", "./frontend"],
    "bundle.txt",
    source_files=True,
    ignore_patterns=["node_modules"],
    max_size=39 * 1024 ** 2,
    quiet=True,
)
```

`directory` (first argument) accepts a single path or a sequence of paths. The function returns `True` on success and `False` on failure and reports problems on stderr.

## Security

**Review a bundle before sharing it.** File contents are copied verbatim; nothing is scanned for or masked.

- Hidden files such as `.env` are skipped by default, but secrets also live in ordinary files.
- `--source-files` includes `*.json`, `*.yaml`, `*.yml`, `*.toml`, `*.ini`, `*.properties` and `*.env.example`. It does not include `*.pem`, `*.key`, `*.p12` or `*.crt`.
- Without `-f` or `--source-files`, every non-binary file is merged.

## Notes and limitations

- **Binary detection is a heuristic.** A NUL byte in the first 1 KiB marks a file as binary, so UTF-16 text is skipped. A NUL byte that appears later in a large file is kept.
- **Unreadable files count as binary.** Files without read permission and broken symlinks are reported as `[binary]`.
- **Symbolic links.** Links to files are followed and merged once per target. Links to directories are not traversed.
- **Overlapping roots.** When input directories contain each other, each file is merged once, under the first path encountered.
- **Tested on Linux** with Python 3.8 through 3.15.

## Development

```bash
# Run the tests (standard library only; pytest also works)
python -m unittest discover -s tests -t .

# Build sdist and wheel into dist/ (needs: pip install build)
python -m build
```

The distribution is named `merge-files-cli` because `merge-files` on PyPI is an unrelated package; the command it installs is `merge-files`. The single module `merge_files.py` is the whole package, and the version is read from `merge_files.__version__`.
