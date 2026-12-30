# Third-party notices / Сторонние компоненты

The [MIT license](LICENSE) applies to the project's own code. Third-party components remain under their original terms. / Лицензия MIT относится к собственному коду проекта; сторонние компоненты сохраняют исходные лицензии.

## Frontend

Every production build emits `THIRD_PARTY_NOTICES.txt` from the exact npm lockfile and installed runtime package license/notice files, including Vite and Rolldown because their emitted browser helpers are part of the production bundle. Open About → Third-party licenses, or `/THIRD_PARTY_NOTICES.txt` on your installation. Version-specific upstream declarations for packages without a standalone license are included in [frontend/licenses](frontend/licenses).

## Python runtime (reviewed 26 December 2026)

These are declarations from wheel metadata for the exact versions in [requirements.lock](requirements.lock); the installed distribution retains original license files in its metadata. This inventory does not replace those license terms.

| Package | Version | Declared license |
|---|---|---|
| alembic | 1.20.1 | MIT |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| asyncpg | 0.32.0 | Apache-2.0 |
| bcrypt | 5.1.0 | Apache-2.0 |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| fastapi | 0.168.5 | MIT |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| h11 | 0.16.0 | MIT |
| httptools | 0.9.0 | MIT |
| idna | 3.22 | BSD-3-Clause |
| Mako | 1.4.3 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| opentelemetry-api | 1.46.2 | Apache-2.0 |
| pillow | 13.0.0 | MIT-CMU |
| pillow_heif | 1.9.0 | BSD-3-Clause |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-settings | 2.16.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| PyJWT | 2.15.1 | MIT |
| pyotp | 2.12.5 | MIT |
| python-dotenv | 1.2.5 | BSD-3-Clause |
| python-multipart | 0.0.37 | Apache-2.0 |
| PyYAML | 6.0.5 | MIT |
| redis | 8.2.1 | MIT |
| SQLAlchemy | 2.1.10 | MIT |
| starlette | 1.11.2 | BSD-3-Clause |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| uvicorn | 0.58.0 | BSD-3-Clause |
| uvloop | 0.24.0 | MIT License |
| watchfiles | 1.3.0 | MIT |
| websockets | 17.4 | BSD-3-Clause |

## Other distributed components

- GIPHY attribution mark: unchanged official asset distributed solely for the required provider attribution under [GIPHY API Terms](https://support.giphy.com/hc/en-us/articles/360028134111-GIPHY-API-Terms-of-Service) and [brand guidelines](https://support.giphy.com/hc/en-us/articles/360022283772-GIPHY-Brand-Guidelines), not the project MIT license. See [asset source/hash](frontend/licenses/giphy-attribution.txt).

- Swagger UI and Redoc: build-time pinned upstream packages; their license/notice files and any supplied JS license companion files are retained alongside self-hosted documentation assets.
- The backend image and frontend images are built on separately licensed upstream Alpine/Python/Node/Nginx images. PostgreSQL and Redis are independent services distributed under their own image/package terms; MIT for Messenger does not change those terms.
- The silent test videos in [tests/fixtures](tests/fixtures) are synthetic local patterns, not third-party recordings.

If you redistribute a built image or bundle, retain the applicable components' original licenses and notices, including their copyright attribution. The license of the Messenger repository is not a blanket license for every dependency.
