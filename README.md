# relay

얇은 handoff CLI. Claude/Codex의 최신 응답을 읽어 반대편 리뷰 요청으로 포장한다.

## 설치

```bash
bash relay/install.sh
```

설치 후 `~/.local/bin` 이 `PATH` 에 있으면 어디서든 `relay` 를 실행할 수 있다.

추가로, 자연어 흐름을 쓰려면 두 agent 의 system 지침에 트리거 규약을 적어둬야 한다:

- `~/.claude/CLAUDE.md` — codex 측 응답을 가져오는 규약
- `~/.codex/AGENTS.md` — claude 측 응답을 가져오는 규약

각 파일에 들어갈 내용은 아래 [agent 지침 템플릿](#agent-지침-템플릿) 참고.

## 자연어로 쓰기 (주요 흐름)

`relay codex ...` / `relay claude ...` 를 직접 칠 일은 거의 없다. Claude/Codex 안에서 자연어로 상대 답을 언급하면 agent 가 트리거 표현을 감지해 자동으로 relay 를 호출한다.

### 흐름

```
Claude 쪽                                 Codex 쪽
┌────────┐                                ┌────────┐
│ 사용자 │ "codex 답 반영해서 다시 짜줘"    │ 사용자 │ "claude 의견 검토해줘"
└───┬────┘                                └───┬────┘
    ▼                                         ▼
┌────────┐  트리거 감지                    ┌────────┐  트리거 감지
│ Claude │ ───► relay claude ...           │ Codex  │ ───► relay codex ...
└────────┘            │                    └────────┘            │
                      ▼                                          ▼
              ~/.codex/sessions/                         ~/.claude/projects/
              codex 마지막 답 추출                       claude 마지막 답 추출
                      │                                          │
                      ▼                                          ▼
              Claude 가 그 답 위에                       Codex 가 그 답 위에
              자기 답을 얹어 사용자에게                  자기 답을 얹어 사용자에게
```

내부적으로 agent 가 실행하는 명령은:

```bash
# Claude 안에서 (codex 답 가져올 때)
relay claude --no-osc52 --stdout-only --no-state ""

# Codex 안에서 (claude 답 가져올 때)
relay codex --no-osc52 --stdout-only --no-state ""
```

### 트리거 표현

상대 ai 의 답을 가리키는 단어가 들어가면 트리거된다.

- Claude 안에서: `codex 의견` / `codex 답` / `codex 가 한 말` / `codex 측` / `옆 ai`
- Codex 안에서: `claude 의견` / `claude 답` / `claude 가 한 말` / `claude 측` / `옆 ai`

### 동사로 의도 지시

| 동사 | 처리 |
|------|------|
| 반영해 / 받아들여 | 상대 답을 받아 내 답을 갱신해서 다시 제시 |
| 검토해 / 평가해   | 동의/반대를 명시하고 근거 |
| 너의 의견 / 어떻게 생각해 | 그 위에 추가 시각 / 다른 각도 |

### 자연어 예시

Claude 안에서:

```
"codex 의견 반영해서 다시 제안해줘"
"codex 답 검토해서 동의 여부 알려줘"
"옆 ai 가 뭐라고 했어? 너 의견은?"
"codex 측 최근 3개 답 흐름 평가해줘"     # → --recent-assistant 3
"codex 와 최근 2번 주고받은 흐름 봐줘"    # → --recent-pairs 2
```

Codex 안에서 (대칭):

```
"claude 답 반영해서 다시 짜줘"
"claude 의견 검토해서 동의 여부 말해줘"
"옆 ai 가 뭐라고 했어? 너 생각은?"
"claude 최근 3개 답 흐름 평가해줘"
"claude 와 최근 2번 대화 흐름 봐줘"
```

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

## 직접 호출 (드문 경우 / 디버그)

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

- `--recent-assistant N`: 마지막 답변 1개 대신 최근 assistant reply N개를 user context와 함께 묶어서 전달
- `--recent-pairs N`: 최근 user/assistant exchange N쌍 전체를 시간순으로 전달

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

## agent 지침 템플릿

자연어 흐름을 활성화하려면 각 agent 의 system 지침 파일에 아래를 복붙한다.

### `~/.claude/CLAUDE.md` 에

````markdown
## relay 도구 (claude ↔ codex 양방향)

이 시스템에 `relay` CLI 가 설치되어 있다 (`~/.local/bin/relay`).

사용자가 다음과 같은 표현으로 codex 의 응답을 언급하면:
- "codex 의견" / "codex 답" / "codex 가 한 말" / "codex 측" / "옆 ai" 등

→ bash 로 다음을 실행해 codex 의 가장 최근 응답을 가져온다:

```
relay claude --no-osc52 --stdout-only --no-state ""
```

stdout 의 `--- codex answer ---` 아래 본문이 codex 의 마지막 응답이다.
사용자가 요청한 동사에 따라 처리:
- **반영해 / 받아들여**: 그 의견 위에 내 답을 갱신해서 다시 제시
- **검토해 / 평가해**: 그 의견에 동의/반대를 명시하고 근거
- **너의 의견 / 어떻게 생각해**: 그 위에 추가 시각 / 다른 각도

도구 호출은 자동으로. 사용자에게 "relay 명령 칠까요?" 같이 묻지 말 것.

codex 의견을 다룰 때 답변 첫 줄에 다음 형식의 1 줄을 반드시 포함:

```
> 본 input: codex — <codex 응답의 1 줄 요지>
```
````

### `~/.codex/AGENTS.md` 에

위 블록에서 `claude` ↔ `codex` 만 서로 바꿔 넣으면 된다 (호출 명령은 `relay codex ...`, 헤더는 `--- claude answer ---`, 트리거는 `claude 의견 / claude 답 / ...`).
