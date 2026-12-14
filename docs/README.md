# Laundry Monitor documentation / Документация

[English](#english) · [Русский](#русский)

## English

### Users

- [Integration overview, installation and configuration](../README.md#laundry-monitor)
- [User manual (EN)](guides/USER_MANUAL.en.md) — settings, calibration, operation and troubleshooting.
- [User manual (RU)](guides/USER_MANUAL.ru.md)
- [Laundry Monitor Card](https://github.com/undel-gh/Laundry-Monitor-Card) — optional Lovelace card, maintained separately.

### Technical reference (canonical English)

- [Specification](reference/SPECIFICATION.md) — product scope and detection model.
- [Requirements](reference/REQUIREMENTS.md) — functional and non-functional requirements.
- [Architecture](reference/ARCHITECTURE.md) — component responsibilities and data flow.
- [Diagnostics contract](reference/DIAGNOSTICS.md) — report sections, privacy projections and schema expectations.
- [State machine](reference/STATE_MACHINE.md) — states, gates, timers, recovery and invariants.
- [Project map](../PROJECT_MAP.md) — task → documentation → implementation → tests.

### Maintainers and releases

- [Release checklist (EN)](maintainers/RELEASE_CHECKLIST.en.md) — authoritative release procedure.
- [Release checklist (RU)](maintainers/RELEASE_CHECKLIST.ru.md)
- [Snapshot persistence investigation (EN)](maintainers/SNAPSHOT_PERSISTENCE.md) — task pressure, HA Store and lifecycle evidence.
- [Runtime option contract (EN)](maintainers/OPTIONS.md) — effective settings and consumers.
- [Static analysis and coverage (EN)](maintainers/STATIC_ANALYSIS.md) — maintainer checks and baseline procedure.
- [Changelog](../CHANGELOG.md) and [GitHub Releases](https://github.com/undel-gh/HA-Laundry-Monitor/releases).
- Versioned release notes: 0.1.10 [EN](releases/0.1.10.md) / [RU](releases/0.1.10.ru.md); 0.1.9 [EN](releases/0.1.9.md) / [RU](releases/0.1.9.ru.md); 0.1.8 [EN](releases/0.1.8.md) / [RU](releases/0.1.8.ru.md); 0.1.8-rc8 [EN](releases/0.1.8-rc8.md) / [RU](releases/0.1.8-rc8.ru.md).

English documentation remains canonical. Published release-note paths and contents remain unchanged.

To verify repository-local Markdown links before opening a PR, install the parser and run:

```sh
python -m pip install markdown-it-py==4.0.0
python scripts/check_doc_links.py
```

Run from the repository root after staging new Markdown files. The check reads tracked Markdown files, validates local paths and heading fragments, and skips external URLs without network access.

## Русский

### Пользователям

- [Обзор интеграции, установка и настройка](../README.md#мониторинг-стирки)
- [Руководство пользователя (RU)](guides/USER_MANUAL.ru.md) — настройки, калибровка, эксплуатация и устранение неполадок.
- [Руководство пользователя (EN)](guides/USER_MANUAL.en.md)
- [Laundry Monitor Card](https://github.com/undel-gh/Laundry-Monitor-Card) — дополнительная Lovelace-карточка, сопровождается отдельно.

### Технический справочник (канонические документы на английском)

- [Спецификация](reference/SPECIFICATION.md) — назначение, область применения и модель обнаружения.
- [Требования](reference/REQUIREMENTS.md) — функциональные и нефункциональные требования.
- [Архитектура](reference/ARCHITECTURE.md) — компоненты и потоки данных.
- [Контракт диагностики (EN)](reference/DIAGNOSTICS.md) — структура отчёта, приватность и контракт схемы.
- [Конечный автомат](reference/STATE_MACHINE.md) — состояния, условия переходов, таймеры и восстановление.
- [Карта проекта](../PROJECT_MAP.md) — задача → документация → реализация → тесты.

### Сопровождение и релизы

- [Контрольный список релиза (RU)](maintainers/RELEASE_CHECKLIST.ru.md)
- [Контрольный список релиза (EN)](maintainers/RELEASE_CHECKLIST.en.md) — нормативная версия.
- [Исследование сохранения snapshot (EN)](maintainers/SNAPSHOT_PERSISTENCE.md) — задачи сохранения, HA Store и lifecycle.
- [Контракт настроек runtime (EN)](maintainers/OPTIONS.md) — параметры и их потребители.
- [Статический анализ и покрытие (EN)](maintainers/STATIC_ANALYSIS.md) — проверки и воспроизводимый baseline.
- [История изменений](../CHANGELOG.md) и [GitHub Releases](https://github.com/undel-gh/HA-Laundry-Monitor/releases).
- Заметки о релизах: 0.1.10 [RU](releases/0.1.10.ru.md) / [EN](releases/0.1.10.md); 0.1.9 [RU](releases/0.1.9.ru.md) / [EN](releases/0.1.9.md); 0.1.8 [RU](releases/0.1.8.ru.md) / [EN](releases/0.1.8.md); 0.1.8-rc8 [RU](releases/0.1.8-rc8.ru.md) / [EN](releases/0.1.8-rc8.md).

Канонической остаётся английская документация. Пути и содержимое опубликованных заметок о релизах не меняются.

Команда проверки ссылок приведена в [английском разделе](#maintainers-and-releases). Проверка читает отслеживаемые Git Markdown-файлы, проверяет локальные пути и якоря заголовков; внешние URL пропускаются без сетевых запросов.
