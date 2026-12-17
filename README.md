# URL Verifier Gateway

URL 검증 코어에 REST와 MCP로 요청을 전달하는 로컬 게이트웨이입니다. 입력한 URL로 연결하지 않습니다. 호출자가 제공한 URL은 로컬 코어로 전달되므로 합성 데이터로 먼저 테스트하세요.

## 실행

Python 3.11 이상과 uv가 필요합니다. 게이트웨이는 127.0.0.1의 8877 포트에서 실행됩니다. 코어는 별도로 같은 네트워크 네임스페이스의 127.0.0.1에서 8765 포트를 사용해야 합니다. 이 저장소에는 판정 엔진이나 실제 기관 데이터가 포함되지 않습니다.

```sh
uv sync --locked
uv run pytest -q
export GATEWAY_KEYS="$(uv run python -c 'import secrets; print(secrets.token_hex(32))')"
uv run python gateway.py
```

같은 키를 사용하는 클라이언트에서 다음과 같이 요청합니다. 실제 키는 소스나 요청 URL에 넣지 마세요.

```sh
curl -sS http://127.0.0.1:8877/v1/verify \
  -H "Authorization: Bearer $GATEWAY_KEYS" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://agency.example/pay"}'
```

- REST는 `POST /v1/verify`에 JSON 객체를 보냅니다. 필수 필드는 `url`이며 코어가 스키마를 검증합니다.
- MCP는 `http://127.0.0.1:8877/mcp`에 같은 Bearer 헤더를 사용합니다. 무상태 Streamable HTTP의 JSON 응답 모드를 지원하며 도구명은 `verify_url`입니다. SSE와 세션 유지 방식은 지원하지 않습니다.
- 입력 URL이 등록 범위에 해당해도 실제 콘텐츠의 안전을 보장하지 않습니다. 합성 코어를 실행한 상태에서 같은 환경 변수로 `uv run python smoke.py`를 실행하면 두 프로토콜의 결과를 비교합니다. 합성 검사 이력이 추가될 수 있습니다.
- `GET /healthz`는 게이트웨이 프로세스만 확인합니다. 코어에 연결할 수 없으면 검증 요청은 503을 반환합니다.

## 접근 정책

`GATEWAY_KEYS`에는 32자 이상의 공백 없는 ASCII 키를 쉼표로 구분해 지정합니다. 운영자가 키를 바꾸고 재시작하면 적용됩니다. 키당 최대 60건까지 즉시 처리하고 초당 1건씩 한도를 회복합니다. `ALLOW_ANONYMOUS=1`일 때만 키 없는 호출을 허용하며 익명 사용자는 최대 10건, 6초당 1건 회복하는 한도를 공유합니다. 잘못된 키는 401로 거부합니다.

두 경로는 프로세스별 동시 처리 10건, 본문 128 KiB, 수신 시간 5초 제한을 공유합니다. 한도 초과 시 429와 Retry-After를 반환합니다. 인증 헤더와 쿠키는 코어로 전달하지 않습니다. 브라우저 Origin이 있는 검증 요청은 거부합니다. 단일 프로세스 로컬 실행용이며 인터넷에 직접 노출하지 마세요.

## 라이선스

[MIT](LICENSE)
