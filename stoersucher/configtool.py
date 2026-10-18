"""Konfigurationsdatei von der Kommandozeile anlegen oder ändern.

Beispiel (wird vom Installationsskript verwendet)::

    python -m stoersucher.configtool /etc/stoersucher/stoersucher.toml \\
        source.type=hackrf storage.data_dir=/var/lib/stoersucher web.host=0.0.0.0

Ohne Wertangaben wird die Datei nur angelegt bzw. geprüft und ausgegeben.
"""

from __future__ import annotations

import sys

from . import config as config_mod


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    path, assignments = args[0], args[1:]
    try:
        cfg = config_mod.load(path)
        changes: dict[str, dict] = {}
        for item in assignments:
            key, sep, value = item.partition("=")
            section, dot, name = key.partition(".")
            if not sep or not dot:
                print(f"Ungültige Angabe '{item}' – erwartet abschnitt.schlüssel=wert", file=sys.stderr)
                return 2
            if (section, name) in (("web", "password_hash"), ("web", "api_token_hash")):
                print("Passwort/Token bitte mit 'python -m stoersucher passwort' bzw. 'token' setzen.", file=sys.stderr)
                return 2
            changes.setdefault(section, {})[name] = value
        if changes:
            cfg.update(changes)
            cfg.save()
    except (config_mod.ConfigError, OSError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    if not changes:
        print(config_mod.dumps_toml(cfg.to_dict()), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
