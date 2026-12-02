# MetroPT-3 개발자 레퍼런스

[전체 아키텍처와 실행 방법](../README.md#architecture) · [점검 함수 21개와 SQL 28곳](inspection-internals.md)

| 확인하고 싶은 질문 | 기능 |
|---|---|
| 재생을 다시 누르면 어느 행부터 읽나? | [1. 데이터 재생과 수집](#replay) |
| 센서 60개 관측에서 나온 80점은 무슨 뜻인가? | [2. CNN 모델과 원점수](#model) |
| 점수가 80을 넘었는데도 왜 정상인가? | [3. 점검과 경보 판정](#inspection) |
| 같은 이벤트인데 보고서마다 왜 지속시간이 다른가? | [4. 이벤트와 보고서 이력](#events) |
| 그래프의 파란 띠와 빨간 점은 무엇을 비교하는가? | [5. 보고서와 센서 조사](#sensors) |
| HTTP API, 보고서 질문, MCP 도구는 어디에 등록하는가? | [6. HTTP API와 LangGraph·MCP 도구](#api) |

<a id="replay"></a>

## 1. 데이터 재생과 수집

대시보드의 **데이터 재생**을 누르면 HTTP 서버의 `ReplayController`가 CSV를 시간순으로 읽는다. 시연 시작은 2020-05-30 08:50:00이다. 처음에는 직전 24시간의 관측을 준비하고 이후 관측은 새 행을 저장할 때마다 시연 시각에 반영한다. 원본 관측 간격은 약 10초이고 재생기는 새 행 하나를 저장한 뒤 1.67초를 기다린다. [재생 설정](../program/config.py) · [재생 스레드](../program/replay_server.py)

| 동작 | 입력 → 결과 | DB에 남는 것 |
|---|---|---|
| 재생 | CSV 한 행 → 센서 관측 한 건 | `raw_sensor_data.timestamp`가 중복이면 건너뛴다. 새 행이면 `simulation_state`의 시각과 수집 건수를 함께 갱신한다. |
| 일시정지와 재개 | 정지 시각 → 재개 후 다음 관측 | 이미 재생한 행이 있으면 마지막 시각보다 늦은 행부터 다시 읽는다. |
| 초기화 | 화면의 초기화 요청 → 시연 시작 상태 | 재생과 점검을 멈추고 기존 수집·점검·이벤트 이력을 지운 뒤 초기 이력을 다시 적재한다. 서버 재시작과 일반 DB 준비는 저장 이력을 보존한다. |

대시보드의 최신 센서값은 시연 현재 시각 이하에서 읽는다. 지난 24시간 그래프는 30분 단위 평균이다. 원본 한 행의 값은 센서 조사 그래프에서 확인한다. [재생 저장과 대시보드 조회](../program/database.py)

<a id="model"></a>

## 2. CNN 모델과 원점수

시연 서버는 저장된 3층 CNN 인코더를 불러온다. 정상으로 간주한 기간의 네 센서 입력을 복원하도록 Autoencoder를 학습했고, 운영 점수에는 인코더가 추출한 특징을 쓴다. [실험 노트북 폴더](../Prototype/) · [저장 모델](../Model/metropt_cnn_3layer_v1.pt) · [추론 코드](../program/cnn_model.py)

| 데이터 용도 | 2020년 기간 | 결정하거나 계산하는 값 |
|---|---|---|
| 학습 | 2월 1일~3월 31일 | 센서 표준화 통계, CNN 가중치, 정상 특징의 대표 중심 16개 |
| 검증·점수 보정 | 4월 1일~4월 10일 | 각 구간에서 가장 가까운 정상 중심까지의 거리 분포 |
| 시연 점검 | 4월 11일 00시부터 해당 점검 기준 시각까지 | 고정한 모델과 보정 분포를 이용한 관측별 점수. 다음 점검은 저장된 처리 위치에서 이어 간다. |

**입력 한 건**은 `TP2`, `Motor_current`, `Oil_temperature`, `DV_pressure` 순서의 연속 관측 60행이다. 인코더에 넣으면 특징 8채널 × 30시점이 나오고, 이를 240개 성분으로 펼쳐 가장 가까운 정상 중심까지의 거리를 구한다. **원점수**는 보정 거리 중 현재 거리 이하인 값의 비율에 100을 곱한 값이다. 가령 80점은 현재 거리가 4월 보정 분포의 약 80백분위에 해당한다는 뜻이다.

단독 호출은 `MetroPTScorer().score(window)`다. 입력은 중복 없이 시각 오름차순인 `DatetimeIndex`를 가진 60행 DataFrame, 반환값은 0~100 실수 한 개다. 잘못된 행 수, 15초 초과 공백, 유한하지 않은 센서값 등은 `ValueError`가 된다. 대시보드 점검에서는 60개가 모이면 첫 점수를 내고, 연속 관측 6개가 추가될 때마다 다시 계산한다. 공백이 15초를 넘으면 다시 모은다. [배치 계산과 반환 행](inspection-internals.md)

비교 노트북 7.1~7.3절에서 입력 구성·학습·보정 과정을, 7.15절에서 모델 저장을 볼 수 있다. 기존 시연의 기록 환경은 PyTorch 2.9.0, scikit-learn 1.6.1, pandas 2.2.3, NumPy 2.1.3이다. 다음은 프로젝트 폴더에서 CSV의 첫 윈도우를 읽는 호출 예시다.

```python
import pandas as pd
from program.cnn_model import MetroPTScorer

window = pd.read_csv("data/MetroPT3(AirCompressor).csv", nrows=60,
                     parse_dates=["timestamp"]).set_index("timestamp")
print(MetroPTScorer().score(window))
```

<a id="inspection"></a>

## 3. 점검과 경보 판정

**AI 점검 실행**은 점검 창을 열고, 창 안의 **점검**은 현재 시연 시각으로 요청을 접수한다. **30분마다 점검**을 켜면 시연 시각이 예약 시각을 지날 때마다 점검을 접수한다. 예약 점검의 보고서 구간은 해당 30분이다. 수동 점검은 직전 완료 점검 이후, 첫 수동 점검은 통상 시연 시작부터 표시한다. 최초 추론에 필요한 4월 11일 이후 이력과 보고서에 표시하는 구간의 시작은 다를 수 있다. [점검 실행 함수·SQL](inspection-internals.md) · [구간 시작 계산](../program/report_queries.py#L53)

| 판정 대상 | 조건과 출력 |
|---|---|
| 관측별 보정점수 | 네 센서값이 연속으로 같은 상태에서 **600초 초과**, 그동안 COMP가 **2회 이상 전환**되면 COMP 점검이 켜진다. 이때 CNN 원점수에 10점을 더하고 100에서 제한한다. CNN 준비 중이면 점수는 비어 있다. |
| 관측별 주의 | 보정점수 **80 이상이 180초 이상** 유지된 것을 새 CNN 점수에서 확인하거나 COMP 점검 조건이 성립하면 주의다. |
| 관측별 경보 | 보정점수 **95 이상이 600초 초과** 유지된 것을 새 CNN 점수에서 확인하면 경보다. 경보가 주의보다 우선한다. |
| 관측별 정상 | 계산된 보정점수가 있고 주의·경보 조건이 성립하지 않으면 정상이다. 기준을 넘은 직후에는 지속시간이 짧아 정상일 수 있다. |
| 구간 전체 판정 | 구간 내 **경보 → 주의** 순으로 우선한다. 둘 다 없고 보정점수 80 이상인 **연속 구간이 3개 이상**이면 관찰, 그 외에 점수가 있으면 정상이다. 점수가 없으면 판정은 비어 있다. |

예를 들어 80점 이상인 관측이 여섯 행 연달아 있으면 하나의 연속 구간이다. 80점 아래로 내려갔다가 다시 넘으면 새 구간이다. 이 때문에 보고서의 ‘3회’는 관측 행 수와 다르다. [판정 규칙 원본](../program/score_rules.py) · [구간 집계](../program/inspection_intervals.py)

<a id="events"></a>

## 4. 이벤트와 보고서 이력

점수가 마감 시각까지 저장되면 `finish_inspection()`이 점검 완료를 기록하고, `store_inspection_events()`가 이벤트를 생성·재사용한 뒤 구간 판정을 저장한다. 이 마감 작업은 한 SQLite 트랜잭션 안에서 처리된다. [마감 호출 순서](../program/database.py#L412) · [이벤트 함수·SQL](inspection-internals.md)

| 저장 위치 | 어느 질문에 답하나 |
|---|---|
| `inspection_readings`, `inspection_checkpoint` | 각 관측의 원점수·보정점수는 얼마이며 다음 처리는 어디서 재개하는가? `score_time`은 원점수를 새로 계산한 시각이다. |
| `inspection_snapshots`, `inspection_period_results` | 어느 기준 시각(`as_of`)에 점검했고, 어떤 관측까지 읽었으며(`reading_time`), 구간 전체 판정은 무엇인가? |
| `inspection_events` | 점수 초과 또는 COMP 신호가 처음 시작된 시각과 이벤트 ID는 무엇인가? 종류와 시작 시각이 같으면 같은 ID를 쓴다. |
| `inspection_event_batches`, `inspection_event_snapshots` | 해당 점검에 적용한 규칙 버전과 이벤트별 확인 종료 시각(`confirmed_until`), 누적 지속시간(`duration_seconds`)은 무엇인가? |

**저장된 사례.** 2020-05-30 09:19:33에 시작한 `EV-SCORE-20200530T091933`을 두 점검에서 조회한 결과다. 실측 행 수는 이벤트 시작부터 각 확인 종료까지 SQLite 원본에서 양 끝을 포함해 센 값이다.

| 보고서 기준 시각 | 확인 종료 시각 | 누적 지속시간 | 실측 행 수 | 당시 확인한 상태 |
|---|---|---:|---:|---|
| 09:20:00 | 09:19:53 | 20초 | 3 | 마지막 관측까지 지속 |
| 09:50:00 | 09:21:32 | 119초 | 13 | 종료 확인 |

09:50 보고서에서는 09:21:32에 보정점수가 기준 아래로 내려갔음을 알 수 있다. 09:20 보고서를 다시 열면 해당 점검에 보존한 20초가 표시된다. [SQLite 테이블 정의](../db_table/schema.sql)

기존 완료 점검에 이벤트 기록이 빠져 있으면 DB 준비 단계에서 저장된 점수를 사용해 보완한다. [기존 이력 처리](../program/database.py#L181)

<a id="sensors"></a>

## 5. 보고서와 센서 조사

**보고서 보기 → 점검 시각 → 보정점수 80 이상 구간**을 선택한다. 보고서 그래프는 점검 구간의 원점수·보정점수와 경보 구간을 보여준다. 선택한 구간의 센서 그래프는 아래 순서로 조회한다.

1. 화면이 점검 시각과 이벤트 ID를 [센서 근거 API](#api)에 보낸다. SQLite에서 그 점검에 저장된 점수 이벤트의 시작 시각과 확인 종료 시각을 찾는다.
2. 해당 구간의 네 센서 실측값을 읽는다. 운전 상태 전환 시점을 계산할 때는 구간 직전 이력도 사용한다. 화면에 반환하는 실측값은 이벤트 시작부터 확인 종료까지다.
3. GraphDB의 SPARQL 조회에서 SQLite 열에 대응하는 센서 이름과 단위를 가져온다. 정상 범위는 4월 원본 CSV에서 계산한다. [센서 조사 함수](../program/event_sensors.py) · [SPARQL](../graphdb/channels.rq) · [정상 범위 계산](../program/sensor_reference.py)

| 차트 표시 | 의미 |
|---|---|
| 실측 선과 빨간 점 | 실측값이 하한보다 낮거나 상한보다 높으면 빨간 점이다. 양 경계값은 정상 범위에 포함한다. |
| 파란 띠 | 4월 1~10일 중 같은 `COMP`·`DV_eletric` 조합에서 계산한 2.5~97.5백분위 범위다. 같은 상태의 기준 표본이 100건 이상이면 보고서가 바뀌어도 같은 수치를 쓴다. 한 이벤트 안에서 밸브 상태가 바뀌면 적용 범위도 바뀔 수 있다. |
| 보라색 점선 | 같은 밸브 상태이면서 전환 후 경과시간대도 같은 기준 표본의 중앙값이다. 시간대별 표본이 부족하면 생략한다. |
| 센서별 이탈 요약 | `compared`는 실제 비교 건수, `above`·`below`는 상·하한 밖 관측 건수, `max_above`·`max_below`는 각 경계에서 가장 멀리 벗어난 양이다. 비교 건수가 0이면 범위 안이라고 결론 내릴 수 없다. |

점에 마우스를 올리면 측정 시각과 실제값을 확인할 수 있다. 기준이 있는 차트의 세로축은 표시 구간에 등장한 밸브 상태의 기준 범위를 사용한다. 축 바깥 관측은 삼각형과 실제값으로 표시한다. 중앙값을 구할 때 전환 후 경과시간을 1분 단위로 묶고, 10분 이상은 한 그룹으로 처리한다. [센서 그래프 표시 코드](../html/event-sensors.js)

<a id="api"></a>

## 6. HTTP API와 LangGraph·MCP 도구

### 기능을 바꿀 때 열 파일

| 변경 목적 | 수정 위치 | 입력 → 수행 결과 |
|---|---|---|
| 화면용 HTTP 경로 추가 | [api_routes.py](../program/api_routes.py)의 `ROUTES` | 메서드·경로 → 호출 함수, JSON 본문 여부, 로컬 접근 여부, 성공 상태 코드 |
| 질문 유형 추가 | [report_questions.py](../program/report_questions.py)의 `QUESTIONS` | 질문 설명 → 조회 도구, 이벤트 선택 여부, 근거 요약 함수, 답변 작성 방식 |
| 조회·계산 결과를 LangGraph와 MCP 도구로 공개 | [report_tools.py](../program/report_tools.py)의 `@report_tool` | 점검 시각·선택 구간 → 공용 Python 함수 호출. 등록한 함수의 이름·인자·설명으로 LangGraph와 MCP 양쪽에 도구를 등록한다. |
| 보고서 SQL 변경 | [report_queries.py](../program/report_queries.py) | 같은 SQLite 읽기 트랜잭션에서 판정, 구간별 관측, 직전 점검과의 차이 조회 |
| 센서 비교 계산 변경 | [sensor_reference.py](../program/sensor_reference.py) | 관측과 기준 표본 → 센서 이탈 통계와 오일 온도 연속 초과시간 |
| 점검 규칙 개정 | [score_rules.py](../program/score_rules.py) | 새 버전을 등록하고 활성 버전을 지정한다. 완료 보고서는 배치에 저장된 규칙 버전과 구간 판정을 읽는다. 초기 버전 보고서에서 판정 기록이 빠진 경우에는 당시 규칙으로 복원한다. |

| 질문 유형 | 사용할 도구 | 필요한 선택 |
|---|---|---|
| 이번 점검의 판정과 이유 (`verdict`) | `get_report_verdict` | 보고서 |
| 직전 점검과의 차이 (`compare`) | `get_report_comparison` | 보고서 |
| 정상 범위를 벗어난 센서 (`sensors`) | `get_sensor_evidence` | 보고서와 이벤트 |
| 오일 온도 상한 초과량과 지속시간 (`oil`) | `get_sensor_evidence` | 보고서와 이벤트 |

예를 들어 현재 센서 조회로 답할 수 있는 질문을 더할 때는 `QUESTIONS`에 기존 도구와 필요한 요약 함수를 연결한다. 분류 프롬프트, 이벤트 선택 안내, 답변의 출처는 등록 정보에서 결정된다. 질문 입력 검증은 `report_chat.py`, 실행 순서는 `report_graph.py`, 제공자별 인증과 호출은 `report_llm.py`가 담당한다.

로컬 서버 주소는 `http://127.0.0.1:8000`이다. 아래 경로는 JSON을 반환한다. 점검 접수는 HTTP 202, 나머지 정상 응답은 200이다. [HTTP 처리 코드](../program/replay_server.py) · [공개 설정값과 저장 조건](../program/llm_settings.py)

| 메서드와 경로 | 호출 시점과 입력 | 응답 또는 변경 |
|---|---|---|
| `GET /api/health` | 서버 상태 확인 | `{"status":"ok"}` |
| `GET /api/dashboard` | 대시보드 갱신 | 재생 상태, 최신 관측, 그래프, 점검 진행 상태, 규칙, 예약 상태 |
| `POST /api/replay/start` | 데이터 재생 | 재생 시작 요청 후 재생 상태 |
| `POST /api/replay/pause` | 일시정지 | 재생 스레드를 멈추고 상태 반환 |
| `POST /api/replay/reset` | 초기화 | 수집·점검 이력을 초기화하고 시작 상태 반환 |
| `GET /api/model` | AI 점검 창 열기 | 등록된 모델명·기간·센서 목록·판정 규칙 |
| `POST /api/analysis` | 수동 점검. 시각은 서버가 시연 DB에서 읽음 | 점검 요청 접수와 현재 상태. 이후 진행 상태는 대시보드에서 조회 |
| `POST /api/analysis/schedule/start` | 30분 자동 점검 켜기 | `enabled`, 다음 시연 예약 시각 `next_due` |
| `POST /api/analysis/schedule/stop` | 예약 끄기 | `enabled=false`, `next_due=null` |
| `GET /api/inspection-report` | 선택 입력 `as_of`. 생략하면 최근 완료 점검 | 시각 목록, 점수 추이, 구간 판정, 이벤트와 진입 근거. 완료 점검이 하나도 없으면 빈 보고서, 완료 이력이 있으나 지정한 시각을 찾지 못하면 404 |
| `GET /api/report-comparison` | 필수 입력 `as_of`. 직전 완료 점검은 서버에서 선택 | 두 점검의 구간 판정, 현재 보고서에 포함된 구간 중 이전 점검 후 새로 시작한 횟수와 시각, 공통 이벤트 ID별 누적 지속 초와 차이. 첫 보고서이면 `previous=null`. |
| `GET /api/event-sensors` | 필수 입력 `as_of`, `event_id` | 점검 당시 센서 근거. 성공·실패 조건은 아래 예시 참고 |
| `POST /api/report-chat` | JSON에 `question`(1~2000자), 완료 보고서 `as_of`, 선택한 점수 구간의 `event_id`(생략 또는 null 가능) | 질문·시각·구간, `provider`, `model`, `answer`, 근거 종류 `source`, 답변 근거로 쓴 구간 `source_event_id`(보고서 전체이면 null), 처리 상태 `status`를 반환한다. 상태는 `answered`, `needs_event`, `unsupported` 중 하나다. 입력·설정 오류는 400, 없는 보고서·구간은 404, JSON 외 형식은 415, 모델·도구 호출 실패는 502다. |
| `GET /api/llm-settings` | 로컬 설정 창 열기 | `provider`, `model`, 키가 설정된 제공자 목록 `configured` |
| `POST /api/llm-settings` | JSON에 `provider`, `model`, `api_key`. 기존 키가 있으면 키 생략 가능 | 프로젝트의 `env/.env`에 저장하고 공개 설정값 반환. 로컬 접근 제한은 403, 잘못된 요청은 400, JSON 외 형식은 415 |

**보고서 질문 처리.** 화면에서 선택한 점검 시각과 구간을 질문 전송 시에 고정한다. 서버는 SQLite에서 완료된 점검과 구간 소속을 확인하고, 설정창에 저장한 모델로 질문 유형을 분류한다. LangGraph가 해당 시각의 판정, 직전 완료 점검과의 차이 또는 구간의 센서 근거를 조회한다. 센서 이탈 목록은 그래프와 동일한 센서별 집계에서 Python이 작성한다. 상한 초과·하한 미달 횟수, 최대 이탈량, 비교 가능한 관측 수를 센서별로 표시한다. 나머지 질문은 선택한 모델이 근거 요약을 받아 답한다. 센서 질문에 구간이 없으면 화면에서 선택을 요청한다. 각 질문은 독립적으로 처리하고 질문 이력은 열린 페이지의 보고서별 메모리에 둔다. [질문 처리](../program/report_chat.py) · [LangGraph 흐름](../program/report_graph.py) · [제공자 호출](../program/report_llm.py)

```json
{"question": "이번 점검 결과가 뭐야?", "as_of": "2020-05-30 09:20:00", "event_id": null}
```

**센서 근거 조회 예시.** 서버와 GraphDB가 실행 중이고 [두 예시 보고서](#events)가 저장된 상태에서 호출한다. 앞의 보고서에서 응답의 `confirmed_until`은 `2020-05-30 09:19:53`, `readings`는 3행이다. 응답에는 `channels`와 `reference`도 들어간다.

```bash
curl --get 'http://127.0.0.1:8000/api/event-sensors' \
  --data-urlencode 'as_of=2020-05-30 09:20:00' \
  --data-urlencode 'event_id=EV-SCORE-20200530T091933'
```

입력이 빠지면 **400**, 선택한 완료 점검에서 해당 점수 이벤트를 찾지 못하면 **404**, GraphDB 센서 정보를 가져오지 못하면 **503**이다. 4월 기준 자료를 읽지 못한 경우에는 센서 API가 실측값과 함께 `reference.message`를 반환할 수 있다.

**같은 조회를 LangGraph에서 호출하기.** `program` 폴더를 기준으로 아래 도구는 대시보드 API가 사용하는 Python 조회 함수를 직접 호출한다. 센서 조회는 로컬 GraphDB와 SQLite를 사용한다. 없는 보고서·구간 또는 센서 카탈로그 조회 실패는 `ToolException`으로 전달한다. [도구와 ToolNode](../program/report_tools.py)

```python
from report_tools import get_report_verdict, get_sensor_evidence

verdict = get_report_verdict.invoke({"as_of": "2020-05-30 09:20:00"})
print(verdict["period_level"], verdict["above_80_count"], verdict["evidence"])
evidence = get_sensor_evidence.invoke({
    "as_of": "2020-05-30 09:20:00",
    "event_id": "EV-SCORE-20200530T091933",
})
oil = evidence["reference"]["summary"]["Oil_temperature"]
spans = evidence["reference"]["oil_above_runs"]
print(oil["compared"], oil["max_above"], spans["count"], spans["longest_observed_seconds"])
```

판정 조회는 완료된 보고서 시각만 받는다. 구간 전체는 `period_level`, 마지막 관측은 `last_observation`, 80점 이상 구간은 `above_80_runs`에 있다. 주의·경보 진입 사유는 `evidence`의 점수 지속 근거(`score`)와 COMP 여부(`comp_check`)에서 읽는다. 점수 준비 중에는 판정이 비어 있을 수 있다. 판정·비교·센서 도구를 등록한 LangGraph 노드는 `report_tools_node`다.

### 로컬 MCP 서버에서 도구 사용하기

MCP 클라이언트에서 표준 입출력(stdio) 서버를 추가한다. 실행 명령은 프로젝트 의존성을 설치한 Python 실행 파일의 절대 경로, 첫 인자는 `program/report_mcp.py`의 절대 경로다. 예를 들어 이 Mac의 Python 경로는 `/opt/anaconda3/bin/python`이다. 클라이언트가 프로세스를 시작하므로 별도 포트 설정은 필요 없다. 먼저 대시보드에서 점검을 완료하여 SQLite 보고서를 준비한다. 센서 조회에는 4월 기준 CSV와 로컬 GraphDB가 필요하다.

| MCP 도구 이름 | 필수 인자 | 반환하는 결과 |
|---|---|---|
| `get_report_verdict` | `as_of` | 해당 보고서 구간 판정과 점수·진입 근거 |
| `get_report_comparison` | `as_of` | 직전 완료 점검과의 판정·구간 횟수·누적 지속시간 차이 |
| `get_sensor_evidence` | `as_of`, `event_id` | 해당 보고서에서 확인한 센서값, 범위 이탈 집계와 오일 상한 초과 구간 |

예를 들어 MCP의 `tools/call`에 `{"name":"get_report_comparison","arguments":{"as_of":"2020-05-30 09:50:00"}}`을 전달한다. 서버는 `REPORT_TOOLS`에서 읽은 도구를 `tools/list`로 제공한다. 따라서 계산식을 수정하면 대시보드·채팅·MCP가 같은 결과를 사용한다. 단독 Python 계산 함수는 직접 등록할 필요가 없다. [MCP 진입점](../program/report_mcp.py) · [등록 도구](../program/report_tools.py)

**오일 온도 초과시간.** 선택한 이벤트에서 밸브 상태별 상한을 엄격히 초과한 관측만 센다. `runs`의 각 항목에는 처음과 마지막 초과 시각, 관측 수, 그 사이의 초(`observed_seconds`), 최대 초과 온도(°C), 종료 사유가 있다. 단일 관측의 시간은 `null`이다. 상한 이하, 기준 누락, 15초 초과 공백은 구간을 끊는다. 끝까지 초과한 경우 `last_observation`으로 표시하고 마지막 관측까지만 센다. `compared=0`이면 비교 자료 부족, `compared>0`이고 초과 구간이 0개면 비교 가능한 관측에서 초과가 없었다는 뜻이다.

생성된 답변의 인용 수치 자동 검증, 과거 유사 사례 검색, 센서별 복원오차, 미래 경보 시점 예측은 후속 개발·연구 항목이다.
