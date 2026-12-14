"""Strict stdlib language data for installers that run before the app or Qt.

Source translations live only in the app language files. A release carries an
explicit selected-data document beside this helper and the component manager.
"""
from functools import lru_cache
import json
import os
from pathlib import Path

REQUIRED_KEYS = (
    'p5.packaging.header.19d11544620f25',
    'p5.packaging.header.1aef0c269391bd',
    'p5.packaging.header.1b2ebb9b38b8c2',
    'p5.packaging.header.30c8d71498d701',
    'p5.packaging.header.33da188a195749',
    'p5.packaging.header.3f04ecf5c675e2',
    'p5.packaging.header.62672b545d5edd',
    'p5.packaging.header.64132b7f21a2fc',
    'p5.packaging.header.66107a6c2ad1b7',
    'p5.packaging.header.677ddf24bc638f',
    'p5.packaging.header.70f78913690a9f',
    'p5.packaging.header.73b6eea3b94814',
    'p5.packaging.header.7e26b4fa176d5e',
    'p5.packaging.header.7fe5ee0fd53c40',
    'p5.packaging.header.80090e82ab6c06',
    'p5.packaging.header.88b51207b8178d',
    'p5.packaging.header.9083d16af2b6b6',
    'p5.packaging.header.9a52516259982d',
    'p5.packaging.header.9ffbf2b4a9f11c',
    'p5.packaging.header.a78cfa581846bb',
    'p5.packaging.header.a88c0737abbfce',
    'p5.packaging.header.ad3b2ff9f693ae',
    'p5.packaging.header.b5839a553a9d34',
    'p5.packaging.header.ba8c744b423b8d',
    'p5.packaging.header.c65db16997040a',
    'p5.packaging.header.c8e03caed6e703',
    'p5.packaging.header.ca749f0efa1358',
    'p5.packaging.header.cd8fe94fe31585',
    'p5.packaging.header.de379ed58f2df1',
    'p5.packaging.header.e2add0809d8e40',
    'p5.packaging.header.ed201e4e2da0d2',
    'p5.packaging.header.f457476ad36aac',
    'p5.packaging.installer.desktop.d3b40f3b747c62',
    'p5.packaging.installer.readme.f3af82caf04c44',
    'p5.packaging.installer.wrapper.852da33e2f56d7',
    'p5.packaging.manager.legacy.64132b7f21a2fc',
    'p5.packaging.manager.legacy.b562ef25c3b020',
    'p5.packaging.manager.message.0b2f00724ecf8c',
    'p5.packaging.manager.message.0e73b973136353',
    'p5.packaging.manager.message.191a1453130c67',
    'p5.packaging.manager.message.21cee20038612d',
    'p5.packaging.manager.message.25755c8c8ba367',
    'p5.packaging.manager.message.2b44c392afa069',
    'p5.packaging.manager.message.3ee92c4159675c',
    'p5.packaging.manager.message.44958c61c1917f',
    'p5.packaging.manager.message.496e0821e35eea',
    'p5.packaging.manager.message.51d8066f5dc91b',
    'p5.packaging.manager.message.5dc9a3bca471fc',
    'p5.packaging.manager.message.6078cc717ca641',
    'p5.packaging.manager.message.6427d3d74076e2',
    'p5.packaging.manager.message.65587545ecf8ff',
    'p5.packaging.manager.message.6c48d14b244f5d',
    'p5.packaging.manager.message.761bee60dfcec0',
    'p5.packaging.manager.message.7b47088d42fc8f',
    'p5.packaging.manager.message.7d7827f24e5c5c',
    'p5.packaging.manager.message.7e192a155b7fd3',
    'p5.packaging.manager.message.7e38b243d493e2',
    'p5.packaging.manager.message.85a1b7c68f90c8',
    'p5.packaging.manager.message.89e958d1609750',
    'p5.packaging.manager.message.8a028ec6b07c7c',
    'p5.packaging.manager.message.8b47588c4adb44',
    'p5.packaging.manager.message.9083d16af2b6b6',
    'p5.packaging.manager.message.94817c14c5a849',
    'p5.packaging.manager.message.9714bccbb49563',
    'p5.packaging.manager.message.9a51fa4418d0b0',
    'p5.packaging.manager.message.9c5a7e29c61860',
    'p5.packaging.manager.message.9d595e3032a7db',
    'p5.packaging.manager.message.9db44b7557624b',
    'p5.packaging.manager.message.a24f5e6821dff4',
    'p5.packaging.manager.message.a28191356b9146',
    'p5.packaging.manager.message.a703e9558da073',
    'p5.packaging.manager.message.aaba1649ad14fc',
    'p5.packaging.manager.message.b423a35f631757',
    'p5.packaging.manager.message.b6e79e212dea6f',
    'p5.packaging.manager.message.ba01089b6539aa',
    'p5.packaging.manager.message.ba593149744640',
    'p5.packaging.manager.message.bd9f92262d1851',
    'p5.packaging.manager.message.c6e07ffad620d6',
    'p5.packaging.manager.message.d0ac7a7bf2cea1',
    'p5.packaging.manager.message.dc58cae5cd60d7',
    'p5.packaging.manager.message.e040f9b9af9613',
    'p5.packaging.manager.message.ea5575a6cabba3',
    'p5.packaging.manager.message.eadc151d3fc81b',
    'p5.packaging.manager.message.eef04c3e7c30cd',
    'p5.packaging.manager.message.f26b7ad6c88649',
    'p5.packaging.manager.message.f744fbe3b96ccc',
    'p5.packaging.manager.message.fb29f5cedcb252',
    'p5.packaging.manager.message.fbecbd1d1d8844',
    'p5.packaging.manager.mode.0ef49212e117d2',
    'p5.packaging.manager.mode.2e8b8c50e4e252',
    'p5.packaging.manager.mode.913700e54ebca1',
    'p5.packaging.manager.prefix.67892abd4029af',
    'p5.packaging.manager.prefix.70687464e16af1',
    'p5.packaging.manager.prefix.9ae876ec2bf0b4',
    'p5.packaging.manager.prefix.c90f46797e7660',
    'p5.packaging.manager.prefix.d37ca9217aa74f',
    'p5.packaging.manager.prefix.ee8859398475f1',
    'p5.packaging.windows.5727b098ba6757',
    'p5.packaging.windows.725e48a3523596',
    'p5.packaging.windows.81fadd8ebb139e',
    'p5.packaging.windows.dd004efc49a6ec',
    'p5.packaging.windows.efca2b1b824e35',
)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate installer language key: ' + key)
        result[key] = value
    return result


def _json(raw):
    return json.loads(raw, object_pairs_hook=_object)


def _source_catalog(folder, language):
    raw = (folder / (language + '.js')).read_text(encoding='utf-8').strip()
    prefix = 'globalThis.EfantasLocale_' + language + ' = '
    if not raw.startswith(prefix) or not raw.endswith(';'):
        raise ValueError('Invalid installer source language wrapper: ' + language)
    data = _json(raw[len(prefix):-1])
    if not isinstance(data, dict) or data.get('language') != language or not isinstance(data.get('messages'), dict):
        raise ValueError('Invalid installer source language catalog: ' + language)
    selected = {}
    for key in REQUIRED_KEYS:
        value = data['messages'].get(key)
        if not isinstance(value, str) or not value:
            raise ValueError('Missing installer language message: ' + key)
        selected[key] = value
    return selected


def validate(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'languages'}
            or type(value['version']) is not int or value['version'] != 1
            or not isinstance(value['languages'], dict) or set(value['languages']) != {'en', 'ko'}):
        raise ValueError('Invalid installer language data.')
    for language, entries in value['languages'].items():
        if (not isinstance(entries, dict) or set(entries) != set(REQUIRED_KEYS)
                or any(not isinstance(message, str) or not message for message in entries.values())):
            raise ValueError('Missing or invalid installer language message: ' + language)
    return value


@lru_cache(maxsize=1)
def bundle():
    installed = Path(__file__).with_name('installer-locales.json')
    if installed.is_file():
        return validate(_json(installed.read_text(encoding='utf-8')))
    # A source checkout has this exact layout. A deployed flat helper never
    # falls back to an ancestor checkout if its payload document was omitted.
    location = Path(__file__).resolve()
    if location.parent.parts[-3:] == ('deploy', 'desktop_preview', 'packaging'):
        folder = location.parents[3] / 'deploy/ops_web/static/desktop/locales'
        if (folder / 'en.js').is_file() and (folder / 'ko.js').is_file():
            return validate({'version': 1, 'languages': {
                language: _source_catalog(folder, language) for language in ('en', 'ko')}})
    raise ValueError('Installer language data is missing.')


def bundle_bytes():
    return (json.dumps(bundle(), ensure_ascii=False, indent=2) + '\n').encode('utf-8')


LOCALE_PICK = 'ko|ko_*|ko.*|ko@*|korean|korean.*'   # the shell form of the rule below (the header, install.sh, the install scripts)


def korean_locale(value):
    """A POSIX locale name for Korean: ko, ko_<territory>, ko.<codeset>, ko@<modifier>, or glibc's korean alias (case-sensitive)."""
    return value in ('ko', 'korean') or value.startswith(('ko_', 'ko.', 'ko@', 'korean.'))


def system_language(environ=None):
    """Korean when the system language is Korean, otherwise English.

    The same rule as the installer header and the app (app_locale.system_language): the first of
    LC_ALL, LC_MESSAGES and LANG that is set decides.
    """
    env = os.environ if environ is None else environ
    for name in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = env.get(name)
        if isinstance(value, str) and value:
            return 'ko' if korean_locale(value) else 'en'
    return 'en'


def text(key, language='ko', values=None):
    if language not in ('en', 'ko'):
        raise ValueError('Unsupported installer language.')
    value = bundle()['languages'][language][key]
    return value.format(**values) if values is not None else value


def translation_map(group):
    data = bundle()['languages']
    prefix = 'p5.packaging.' + group + '.'
    return {data['en'][key]: data['ko'][key] for key in REQUIRED_KEYS if key.startswith(prefix)}


def mode_names(language):
    data = bundle()['languages']
    names = {'local': 'Analyze on this PC', 'remote': 'Analyze on another device', 'sample': 'Sample server'}
    keys = {data['en'][key]: key for key in REQUIRED_KEYS if key.startswith('p5.packaging.manager.mode.')}
    return {mode: data[language][keys[name]] for mode, name in names.items()}


def render_template(template, substitutions):
    for token, key in substitutions.items():
        if token not in template:
            raise ValueError('Installer language template token is missing.')
        template = template.replace(token, text(key))
    if '@I18N_' in template:
        raise ValueError('Installer language template token is unresolved.')
    return template
