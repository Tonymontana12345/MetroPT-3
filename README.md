# MetroPT-3 · 열차 압축기 시계열 이상탐지 대시보드

열차 압축기의 센서 데이터를 시간순으로 재생하고, **언제 정상 운전 패턴에서 벗어났는지** 점검하는 로컬 애플리케이션입니다. 보고서에서 점수 초과 구간을 선택하면 당시 네 센서의 실측값과 정상 범위를 비교할 수 있습니다. 각 보고서에는 **그 점검 시각까지 관측한 근거**가 남습니다.

[실행 방법](#실행) · [개발자 레퍼런스](docs/reference.md) · [소프트웨어 아키텍처](#architecture) · [원본 데이터](https://doi.org/10.24432/C5VW3R)

## 실제 점검 사례

2020년 5월 30일 09:19:33에 보정점수가 80점 이상으로 올라갔습니다. 아래 두 보고서는 같은 이벤트 `EV-SCORE-20200530T091933`을 서로 다른 점검 시각에 기록한 결과입니다.

| 보고서 시각 | 해당 점검에서 확인한 내용 | 누적 지속시간 |
|---|---|---:|
| 09:20 | 마지막 관측인 09:19:53까지 기준 이상이었습니다. | 20초 |
| 09:50 | 09:21:32에 점수가 기준 아래로 내려간 것을 확인했습니다. | 1분 59초 |

09:50 이후에 09:20 보고서를 다시 열면 당시 확인한 **20초**가 표시됩니다. 보고서 시각을 고정하고 이벤트별 확인 종료 시각을 따로 저장하기 때문입니다. [저장 구조와 두 보고서 비교](docs/reference.md#events)

## 데이터와 모델

**MetroPT-3 Dataset**은 운행 중인 열차 공기공급장치에서 수집한 15개 신호로 구성된 공개 시계열 데이터입니다. 데이터 제공자는 N. Davari, B. Veloso, R. Ribeiro, J. Gama이며, UCI Machine Learning Repository에 공개된 데이터의 라이선스는 **CC BY 4.0**입니다. [UCI 데이터 설명·다운로드](https://archive.ics.uci.edu/dataset/791/metropt%2B3%2Bdataset) · [데이터셋 DOI](https://doi.org/10.24432/C5VW3R)

| 단계 | 이 프로젝트에서 사용한 방법 |
|---|---|
| 정상 패턴 학습 | 2020년 2월 1일~3월 31일을 정상 기준으로 삼아 `TP2`, `Motor_current`, `Oil_temperature`, `DV_pressure` 네 센서의 연속 관측 60행으로 3층 CNN Autoencoder를 학습했습니다. |
| 점수 보정 | 4월 1~10일에 측정한 특징 거리 분포를 기준으로, 현재 구간이 정상 패턴에서 얼마나 멀리 떨어졌는지 0~100 백분위 점수로 나타냅니다. |
| 점검과 경보 | 4월 11일부터 선택한 시연 시각까지 점검합니다. CNN 원점수에 COMP 전환을 이용한 센서 응답 점검을 반영하고, 보정점수의 지속시간과 반복 횟수로 구간을 정상·관찰·주의·경보로 판정합니다. |
| 센서 조사 | 선택한 이벤트의 실측값을 4월 1~10일 같은 밸브 운전 상태의 정상 범위와 비교합니다. 센서별 이탈 방향과 크기를 확인할 수 있습니다. |

이상 징후를 감지하고 보고서 채팅에서 판정 이유, 직전 완료 점검과의 차이, 정상 범위를 벗어난 센서, 오일 온도 초과량과 지속시간을 조회할 수 있습니다. 미래 경보 시점 예측은 후속 연구 항목입니다. [모델 점수의 의미](docs/reference.md#model) · [판정 규칙](docs/reference.md#inspection)

## 실행

1. UCI에서 데이터셋을 받아 압축을 풀고, 이 README와 같은 위치의 `data/` 폴더에 **`MetroPT3(AirCompressor).csv`**를 넣습니다. 원본 CSV는 Git 저장소에서 제외합니다. [다운로드 페이지](https://archive.ics.uci.edu/dataset/791/metropt%2B3%2Bdataset)
2. **이 README와 `requirements.txt`가 있는 폴더**에서 아래 명령을 실행합니다. 같은 Python 환경으로 의존성을 설치하고 서버를 시작합니다.

   ```bash
   python3 -m pip install -r requirements.txt
   python3 program/init_db.py
   python3 program/replay_server.py
   ```

3. 브라우저에서 [로컬 대시보드](http://127.0.0.1:8000)를 엽니다. 재생과 CNN 점검에는 저장된 모델을 사용합니다. **보고서에서 센서별 실측 그래프까지 열려면** Docker로 GraphDB를 실행하고 `metropt3` 저장소에 센서 관계를 등록합니다. [GraphDB 실행·등록 매뉴얼](graphdb/README.md)

### 첫 점검 해보기

1. **재생**을 눌러 시연 시각을 진행합니다. 기본 시작 시각은 2020-05-30 08:50입니다. 약 10초 간격의 관측을 1.67초마다 한 행씩 재생하므로 시연 시각 10분은 실제 약 100초에 해당합니다.
2. **AI 점검 실행 → 점검**으로 현재 시각까지 점검합니다. **30분마다 점검**을 켜면 시연 시각 기준으로 예약됩니다. 새 시연에서 09:20·09:50 보고서를 만들려면 08:50에 예약을 먼저 켠 뒤 재생합니다.
3. 점검이 완료되면 **보고서 보기**에서 시각을 선택합니다. **보정점수 80점 이상 타임라인**에서 구간을 누르면 해당 시각까지의 센서값과 정상 범위가 열립니다.
4. 보고서에 질문하려면 **설정 ⚙**에서 OpenAI 또는 Anthropic과 사용할 모델 ID, API 키를 저장합니다. 보고서 전체에서 판정 이유나 직전 점검과의 차이를 물어보거나 타임라인 구간을 선택해 센서 이탈을 질문합니다. 서버가 선택한 제공자에 질문과 근거 요약을 보냅니다.

서버를 다시 시작하면 저장한 시각부터 재개할 수 있습니다. 화면의 **초기화**는 기존 수집·점검·보고서 이력을 지우고 시연 시작 상태로 되돌립니다. 설정 창에서 저장한 제공자·모델·API 키는 로컬 `env/.env`에서 관리합니다.

<a id="architecture"></a>

## 소프트웨어 아키텍처

Python 서버가 CSV를 재생하고 SQLite에 관측값·점수·점검별 이벤트를 저장합니다. HTML·JavaScript 대시보드는 HTTP API로 보고서를 읽습니다. 센서 근거 API는 GraphDB의 설비·센서 정의와 SQLite의 실측값을 연결하며, LangGraph 조회 도구는 점검 시각과 이벤트 ID로 화면 API와 같은 Python 조회 함수를 호출합니다. [기능별 수정 위치](docs/reference.md#기능을-바꿀-때-열-파일)

```mermaid
flowchart LR
  UI[보고서 화면] --> API[HTTP API 등록]
  API --> Queries[보고서 조회와 센서 계산]
  API --> Chat[보고서 채팅]
  Chat --> Questions[질문 유형과 도구 선택]
  Questions --> Tools[등록된 Python 도구 3개]
  MCP[로컬 MCP 클라이언트] -->|stdio| Server[MCP 서버]
  Server --> Tools
  Tools --> Queries
  Queries --> DB[(SQLite)]
  Queries --> Ref[4월 기준 CSV와 GraphDB]
```

[MCP 실행 방법과 도구 입력값](docs/reference.md#로컬-mcp-서버에서-도구-사용하기)

| 더 살펴볼 내용 | 문서와 코드 |
|---|---|
| 재생, CNN 모델, 판정 규칙, 이벤트 저장, 센서 비교, HTTP API | [기능별 개발자 레퍼런스](docs/reference.md) |
| 점검 함수의 입출력과 SQLite 쿼리의 읽기·쓰기 동작 | [점검 함수와 SQL 목록](docs/inspection-internals.md) · [DB 스키마](db_table/schema.sql) |
| 센서 근거 API 호출 예시와 LangGraph 도구 | [HTTP API 레퍼런스](docs/reference.md#api) · [조회 도구 코드](program/report_tools.py) |
| 모델 실험과 실행에 사용하는 모델 | [실험 노트북](Prototype/) · [저장 모델](Model/) |
| 소프트웨어 아키텍처 다이어그램 | [편집용 Mermaid 원본](docs/architecture.mmd) |
