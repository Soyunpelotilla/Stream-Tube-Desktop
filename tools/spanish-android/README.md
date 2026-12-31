# Spanish (es-ES) patch for Stream Tube Android

Reapplies the Spanish translation of **only the Android app**
(`Android/StreamTube-Android/`) on a fresh upstream tree, with the visible
app name and launcher icon changed to YouTube. The desktop Rust code is
not touched.

```sh
python3 tools/spanish-android/apply_spanish.py            # apply
python3 tools/spanish-android/apply_spanish.py --check    # report only
python3 tools/spanish-android/apply_spanish.py --check --report remaining.txt
```

What it does:

- Replaces exact Kotlin string literals listed in `dictionary.json`
  (scopes adapted from the 1-play Spanish patch, plus Stream Tube-only
  entries), only in the files each scope covers. SQL, JSON/API keys,
  URLs, preference keys, stored values and YouTube queries are never in
  the dictionary.
- Applies the small exact `code_edits` (error-message prefixes that must
  match translated messages, app name YouTube, caption-alignment labels, and the in-app updater
  pointing only at the Spanish fork `Soyunpelotilla/Stream-Tube-Desktop`
  (`REPO`/`ALLOWED_REPOS` in `AppUpdater.kt`), so it never offers the
  author's English build signed with a different key)
  and `test_edits` (test expectations for translated labels).
- Adds Spanish words to the SettingIcons rules and to the hidden
  settings search keywords, keeping the English ones.
- Installs `res/values-es` from `values-es/` (220 strings + 13 plurals,
  app_name = YouTube) and adds the `es` locale to `locales_config.xml`.
- Installs the YouTube launcher icon from `res-overrides/`: white
  background, red rounded rectangle with white triangle, monochrome
  variant, and the in-app `ic_logo_mark`. All colour icon aliases
  (red/purple/blue/teal/green/amber) get the same white background, so
  choosing a colour in settings no longer changes the icon.

It is idempotent: a second run changes nothing. `known-remaining.txt`
is the baseline of literals left after applying (keys, URLs, proper
names and the Spanish translation itself); compare a fresh `--report`
against it after an upstream update to spot new untranslated UI text,
and regenerate it whenever the dictionary changes.
