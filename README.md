# relay

얇은 handoff CLI. Claude/Codex의 최신 응답을 읽어 반대편 리뷰 요청으로 포장한다.

## 설치

```bash
bash relay/install.sh
```

설치 후 `~/.local/bin` 이 `PATH` 에 있으면 어디서든 `relay` 를 실행할 수 있다.

## 사용

```bash
relay codex "이 설계의 구멍만 봐줘"
relay claude "codex 의견 반영해서 다시 제안해줘"
relay claude --codex-mode response-item "중간 출력까지 포함해서 확인해줘"
relay codex --recent-assistant 3 "claude의 최근 3개 의견을 검토해줘"
relay codex --recent-pairs 2 "최근 2번 대화를 보고 흐름을 평가해줘"
```

기본 동작:

- `relay codex ...`
  - 최신 Claude transcript 에서 마지막 assistant 답변 추출
  - instruction 을 앞에 붙여 stdout 출력
  - `~/.relay/outbox/to_codex.md` 저장
  - OSC 52 로 클립보드 복사 시도

- `relay claude ...`
  - 최신 Codex transcript 에서 마지막 assistant 답변 추출
  - 기본은 `task_complete.last_agent_message` 사용
  - 필요 시 `--codex-mode response-item` 로 전환 가능

- `--recent-assistant N`
  - 마지막 답변 1개 대신 최근 assistant reply N개를 user context와 함께 묶어서 전달
  - 예: "claude의 마지막 3개 의견"

- `--recent-pairs N`
  - 최근 user/assistant exchange N쌍 전체를 시간순으로 전달
  - 예: "최근 2번 대화 흐름"

## 출력 헤더

추출된 응답 위에 메타데이터 2 줄이 자동으로 붙는다:

```
--- codex answer ---
[msg-id: codex@2026-04-26T14:42:51.568000+09:00#019dc84f-d30f-7820-b871-4b238255f9f1]
[last-seen-from: claude@2026-04-26T10:56:00+09:00]
<본문>
```

- `msg-id`: 추출된 메시지의 식별자. KST timestamp에 transcript native id를 붙이고, native id가 없으면 assistant 메시지 순번 suffix를 붙인다.
- `last-seen-from`: relay 가 직전에 본 **반대편 메시지**. 정확한 reply graph 가 아니라 추정치라서, 같은 쪽 연속 응답 / 새 thread 시작 / 사용자 직접 개입 시 잘못된 관계처럼 보일 수 있다. 강한 의미로 해석 금지.

상태는 `~/.relay/last_seen.json` (또는 `--state-dir/last_seen.json`) 에 저장된다.

## 옵션

- `--state-dir`: outbox 및 state 파일 저장 위치 변경
- `--claude-root`: Claude transcript root 변경
- `--codex-root`: Codex transcript root 변경
- `--no-osc52`: 클립보드 복사 비활성화
- `--stdout-only`: 파일 저장 없이 stdout 만 출력
- `--no-state`: `last_seen.json` 갱신 비활성화 (조회 전용 / read-only fs 환경)
- `--recent-assistant N`: 최근 assistant reply N개를 user context와 함께 relay
- `--recent-pairs N`: 최근 user/assistant exchange N쌍을 relay

read-only 환경에서 조회만 할 때는 보통 `--stdout-only --no-state` 조합을 함께 쓴다.
