# AI 점검 함수와 SQL 목록

[기능별 개발자 레퍼런스](reference.md) · [점검과 경보 판정](reference.md#inspection) · [이벤트와 보고서 이력](reference.md#events)

**점검 버튼을 누르면 무엇이 저장되는가?** 버튼을 누른 시점에는 시연 시각으로 점검 요청 한 건을 등록한다. 백그라운드 작업이 센서값을 읽고 관측별 점수를 저장한다. 지정한 시각까지 계산을 끝내면 점검을 마감하고, 그때까지 확인된 이벤트와 누적 지속시간을 해당 보고서에 기록한다.

| 읽는 순서 | 코드에서 찾을 이름 | 역할 |
|---|---|---|
| 1 | `Inspection.start` → `start_pending` → `run` | 요청을 접수하고 미완료 점검을 시각 순서대로 실행 |
| 2 | `advance` → `process_rows` → [`store_scored_batch`](../program/database.py#L403) | 미처리 센서값을 한 묶음 읽고 관측별 점수와 작업 진도를 함께 저장 |
| 3 | [`finish_inspection`](../program/database.py#L412) → `store_inspection_events` → `save_period_result` | 점검 마감, 이벤트와 점검별 지속시간 저장, 구간 판정 저장 |
| 4 | `interval_history`, `event_snapshots`, `report_evidence` | 보고서에 필요한 그래프, 이벤트 목록, 주의·경보 진입 근거 조회 |

**시각을 읽는 법.** `as_of`는 선택한 보고서의 점검 기준 시각, `reading_time`은 그 점검에 포함된 마지막 센서 관측 시각이다. `score_time`은 CNN이 원점수를 실제로 새로 계산한 시각이다. `confirmed_until`은 해당 보고서에서 특정 이벤트의 지속시간을 어디까지 확인했는지 나타낸다.

아래 표에서 `db`는 SQLite 연결, `ctx`는 직전 센서 행까지의 계산 상태다. SQL의 입력은 `?`에 전달하는 순서로 적었다. ‘없음’인 쿼리는 코드에 적힌 고정 조건만 사용한다.

### 1. 점검 접수와 실행

[inspection.py](../program/inspection.py#L20)

| 함수 | 입력 | 반환값 또는 동작 |
|---|---|---|
| `Inspection.__init__` | 없음 | 작업 스레드 참조, 중지 신호, 잠금을 준비한다. |
| `start` | 없음 | DB에서 시연 시각을 읽고 점검을 접수한다. 작업 시작을 요청한 뒤 현재 상태를 반환한다. |
| `start_pending` | 없음 | 미완료 요청이 있고 실행 중인 작업이 없으면 스레드 하나를 시작한다. 반환값은 없다. |
| `stop` | 없음 | 중지 신호를 보내고 실행 중인 스레드가 끝날 때까지 기다린다. |
| `run` | 없음 | 모델을 열고 대기 요청을 처리한다. 최초 과거 데이터 적재, 반복 점검, 오류 기록을 맡는다. |
| `advance` | 모델, 점검 마감 시각 | 센서 행 한 묶음을 처리해 저장하면 `True`. 처리할 행이 없으면 점검을 마감하고 `False`. |

| 소스 줄 | SQL 동작과 대상 | 입력 | 결과 또는 기록 목적 |
|---|---|---|---|
| 28 | `BEGIN IMMEDIATE` | 없음 | 시연 시각 읽기와 요청 등록을 하나의 쓰기 트랜잭션으로 묶는다. |
| 29 | `SELECT simulated_time` · `simulation_state` | 없음 | 현재 시연 시각 한 개를 읽는다. |
| 30 | `INSERT OR IGNORE` · `inspection_snapshots` | 현재 시연 시각 | 같은 시각의 요청이 없으면 점검을 접수한다. |
| 40 | `SELECT 1` · `inspection_snapshots` | 없음 | 미완료 요청이 하나라도 있으면 한 행을 반환한다. |
| 42 | `INSERT OR IGNORE` · `inspection_checkpoint` | 없음 | 작업 진도를 보관할 행 1번이 없으면 만든다. |
| 43 | `UPDATE` · `inspection_checkpoint` | 없음 | 이전 오류를 지우고 과거 자료 준비 여부에 따라 적재 또는 점검 상태로 바꾼다. |
| 62 | `SELECT as_of` · `inspection_snapshots` | 없음 | 가장 오래된 미완료 요청 시각 한 개를 반환한다. |
| 65 | `UPDATE` · `inspection_checkpoint` | 없음 | 대기 요청이 모두 처리되면 작업 상태를 완료로 기록한다. |
| 68 | `SELECT history_ready` · `inspection_checkpoint` | 없음 | 초기 과거 데이터 적재가 끝났는지 읽는다. |
| 76 | `executemany(INSERT_SQL)` · `raw_sensor_data` | 여러 CSV 행. 행마다 원본 행 번호, 시각, 센서값들 | 과거 관측을 일괄 저장한다. 이미 저장한 시각은 건너뛴다. [INSERT 정의](../program/database.py#L48) |
| 78 | `UPDATE` · `inspection_checkpoint` | 없음 | 과거 데이터 준비 완료와 점수 계산 시작을 기록한다. |
| 84 | `UPDATE` · `inspection_checkpoint` | 오류 메시지 | 작업 상태와 오류 내용을 저장한다. |
| 89 | `SELECT *` · `inspection_checkpoint` | 없음 | 마지막 처리 시각과 직전 계산 상태를 읽는다. |
| 90 | `SELECT` · `raw_sensor_data` | 4월 11일 시작 시각, 마지막 처리 시각, 점검 마감 시각, 최대 행 수 | 시작 시각 이상이면서 마지막 처리 시각보다 늦고 마감 시각 이하인 관측을 시간순으로 최대 1,536행 읽는다. 결과는 시각, 모델 입력 센서값, COMP다. |

### 2. 관측별 CNN 점수와 판정

[inspection_scoring.py](../program/inspection_scoring.py#L11)

| 함수 | 입력 | 반환값 또는 동작 |
|---|---|---|
| `second` | 관측 시각 문자열 | 2020년 1월 1일 0시부터의 경과 초를 정수로 반환한다. |
| `score_windows_for_batch` | 모델, 시간순 센서 행들, 직전 상태 | 행별 경과 초, 연속 관측 수, 새 CNN 점수를 계산한 행 번호와 점수의 대응표를 반환한다. 다음 계산에 필요한 센서값을 직전 상태에 남긴다. |
| `process_rows` | 모델, 시간순 센서 행들, 직전 상태 | CNN 원점수와 COMP 점검 조건으로 보정점수와 관측별 단계를 계산해 저장용 행 목록을 반환한다. |

여기서는 SQL을 실행하지 않는다. 결과 한 행의 순서는 **관측 시각 → 연속 관측 수(최대 60) → CNN 원점수 → 보정점수 → CNN 계산 시각 → COMP 점검 여부(0 또는 1) → 관측별 단계**다. 새 CNN 계산 시점 사이에는 직전 원점수를 사용한다. 관찰 단계는 이후 점검 구간 전체에서 정한다. [판정 규칙](../program/score_rules.py)

### 3. 점수를 연속 구간으로 묶기

[inspection_intervals.py](../program/inspection_intervals.py#L7)

| 함수 | 입력 | 반환값 또는 동작 |
|---|---|---|
| `SignalRuns.__init__` | 없음 | 현재 구간, 마지막 시각, 종료된 구간 목록을 초기화한다. |
| `resume` | 시작 시각, 마지막 확인 시각, 단계, 이전부터 이어졌는지 여부 | 진행 중인 구간을 복원한다. |
| `segment` | 끝 시각, 종료 사유, 종료 확인 시각(선택) | 시작·끝·지속 초·종료 사유 등을 담은 구간 하나를 반환한다. |
| `observe` | 관측 시각, 조건 충족 여부, 단계, 데이터 단절 여부, 이어짐 표시 | 관측 하나를 반영해 구간을 열거나 유지하거나 닫는다. 단절 시에는 직전 관측 시각에서 닫는다. |
| `segments` | 없음 | 종료된 구간과 마지막 관측까지 진행 중인 구간을 목록으로 반환한다. |
| `interval_history` | DB, 시작·끝 시각, 그래프 점 포함 여부, 판정 규칙(선택) | 구간 직전과 구간 내 점수 행을 읽어 요약을 반환한다. |
| `summarize_interval` | 구간 내 행들, 직전 한 행, 시작 시각, 그래프 점 포함 여부, 판정 규칙(선택) | 점수 추이, 주의·경보 구간, 80점 이상 구간, 구간 판정, 신규 구간 수와 이전부터 지속 여부를 반환한다. |
| `finish` (내부 함수) | 주의·경보 구간, 끝 시각, 종료 사유 | 해당 구간에 종료 시각과 지속 초, 종료 사유를 기입한다. |

| 소스 줄 | SQL 동작과 대상 | 입력 | 결과 또는 조회 목적 |
|---|---|---|---|
| 44 | `SELECT` · `inspection_readings` | 시작 시각 | 시작 직전 한 행을 읽어 왼쪽 경계에서 이어진 신호를 판단한다. |
| 46 | `SELECT … BETWEEN` · `inspection_readings` | 시작 시각, 끝 시각 | 양 끝을 포함한 모든 관측의 시각·원점수·보정점수·단계·관측 수를 시간순으로 읽는다. |

### 4. 이벤트 ID와 점검 당시의 지속시간

[inspection_events.py](../program/inspection_events.py#L6)

| 함수 | 입력 | 반환값 또는 동작 |
|---|---|---|
| `store_inspection_events` | DB, 점검 기준 시각, 점검 구간 시작 시각, 규칙 버전(선택) | 해당 버전의 주의 기준점수 이상과 COMP 점검 신호를 각각 추적한다. 이벤트 본체, 점검 정보, 점검별 이벤트 기록을 저장한다. 반환값은 없다. |
| `event_snapshots` | DB, 선택한 점검 기준 시각 | 해당 점검의 이벤트 목록을 반환한다. 각 항목에 ID, 종류, 시작 시각, 확인 종료 시각, 누적 지속 초, 종료 사유, 규칙 버전이 들어간다. |

| 소스 줄 | SQL 동작과 대상 | 입력 | 결과 또는 기록 목적 |
|---|---|---|---|
| 8 | `SELECT 1` · `inspection_event_batches` | 점검 기준 시각 | 해당 점검의 이벤트 저장이 끝났으면 재처리를 생략한다. |
| 10 | `SELECT reading_time` · `inspection_snapshots` | 점검 기준 시각 | 완료된 점검의 마지막 실제 관측 시각을 반환한다. |
| 13 | `SELECT as_of, reading_time` · `inspection_event_batches` | 이번 점검 기준 시각 | 직전 점검의 기준 시각과 마지막 관측 시각을 읽는다. |
| 19 | `SELECT kind, start_time` · `inspection_events` | 직전 마지막 관측 시각, 직전 점검 기준 시각 | 당시 열려 있던 이벤트의 종류와 시작 시각을 읽어 같은 이벤트를 이어 간다. |
| 25 | `SELECT` · `inspection_readings` | 직전 마지막 관측 시각(최초에는 빈 문자열), 이번 마지막 관측 시각 | 새 관측의 시각·보정점수·COMP 점검 여부·관측 수를 읽는다. |
| 39 | `INSERT … ON CONFLICT DO UPDATE` · `inspection_events` | ID, 종류, 시작 시각, 끝 시각, 종료 확인 시각, 종료 사유, 이번 점검 기준 시각 | 종류와 시작 시각으로 만든 ID를 등록한다. 같은 ID는 같은 시각 또는 더 나중 점검에서 확인한 종료 정보로 갱신한다. |
| 48 | `INSERT` · `inspection_event_batches` | 점검 기준 시각, 마지막 관측 시각, 구간 시작 시각, 규칙 버전 | 점검 한 건의 이벤트 처리 범위와 적용 규칙을 저장한다. |
| 52 | `INSERT … SELECT` · `inspection_event_snapshots` | 기준 시각, 기준 시각, 마지막 관측 시각, 기준 시각, 마지막 관측 시각, 구간 시작 시각 | 이벤트별로 그 점검까지 확인한 끝 시각·지속 초·종료 사유를 저장한다. |
| 66 | `SELECT … JOIN` · 위 이벤트 관련 세 테이블 | 선택한 점검 기준 시각 | 점검별 기록에 이벤트 종류·시작 시각·규칙 버전을 연결해 보고서용 목록을 반환한다. |

[09:20과 09:50 보고서의 실제 저장 기록 비교](reference.md#events)

### 5. 주의와 경보에 진입한 근거 조회

[inspection_evidence.py](../program/inspection_evidence.py#L8)

| 함수 | 입력 | 반환값 또는 동작 |
|---|---|---|
| `comp_evidence` | DB, 확인할 관측 시각 | 네 아날로그 센서가 같은 값을 유지한 시작 시각, 지속 초, 그동안 COMP가 전환된 횟수를 반환한다. |
| `report_evidence` | DB, 그래프 시작 시각, 점검의 마지막 관측 시각, 판정 규칙(선택) | 표시 기간과 겹치는 주의·경보 진입 목록을 반환한다. 진입 당시의 점수, 성립한 점수 조건의 유지 시간과 범위, 해당되는 COMP 근거를 담는다. 마지막 관측이 없으면 빈 목록이다. |

| 소스 줄 | SQL 동작과 대상 | 입력 | 결과 또는 조회 목적 |
|---|---|---|---|
| 9 | `SELECT` · `raw_sensor_data` | 확인할 관측 시각 | 4월 11일부터 입력 시각까지 TP2·Motor_current·Oil_temperature·DV_pressure·COMP를 최신순으로 읽는다. 함수는 아날로그 값이 달라지거나 관측 간격이 15초를 넘으면 되짚기를 끝낸다. |
| 31 | `SELECT timestamp` · `inspection_readings` | 그래프 시작 시각, 주의 기준점수 80 | 그래프 시작 전 데이터가 끊겼거나 점수·COMP 지속 조건이 풀린 마지막 기준 시각을 찾는다. |
| 36 | `SELECT` · `inspection_readings` | 찾은 기준 시각(없으면 빈 문자열), 마지막 관측 시각 | 시각·관측 수·단계·원점수·보정점수·CNN 계산 시각·COMP 여부를 읽어 주의·경보 진입 조건을 재구성한다. |
