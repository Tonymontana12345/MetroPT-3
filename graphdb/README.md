# MetroPT-3 GraphDB 실습 매뉴얼

이 실습에서는 **“모터를 조사하려면 SQLite에서 어느 열을 읽어야 할까?”**라는 질문에 답하는 그래프를 만든다. 완료하면 GraphDB에서 `모터 → Motor_current → raw_sensor_data.Motor_current`를 조회하고, SQLite에서 그 열의 실제 전류값을 확인할 수 있다.

## 1. TP2 하나로 관계 정의하기

GraphDB는 RDF 문장인 **주어·관계·목적어**를 저장하고 SPARQL로 조회하는 데이터베이스다. Workbench는 브라우저에서 GraphDB를 쓰는 화면이고 Docker는 이 실습에서 서버를 실행하는 방법이다.

```turtle
@prefix metro: <urn:metropt3:> .

metro:Compressor metro:hasChannel metro:TP2 .
metro:TP2 metro:unit "bar" .
metro:TP2 metro:sqliteColumn "TP2" .
```

첫 줄의 `@prefix`는 이 프로젝트의 식별자를 짧게 쓰기 위한 선언이다. 그 아래 세 문장은 각각 **압축기를 조사할 때 TP2를 본다**, **TP2의 단위는 bar다**, **SQLite의 열 이름은 TP2다**라는 뜻이다. `metro:TP2`는 그래프에서 다른 문장과 연결할 수 있는 노드이고, 따옴표로 감싼 `"TP2"`는 열 이름을 담은 문자열이다.

관계를 정할 때는 연구진이 제공한 *Additional Variable Information*에서 각 채널이 측정하거나 제어하는 대상을 확인했다. `hasChannel`은 조사 대상과 신호의 의미를 연결한다. 예를 들어 `DV_pressure`는 건조탑 배출 시의 압력 강하이고, `COMP`는 압축기 흡입 밸브의 전기 신호다. 설비의 물리적 설치 위치나 고장의 인과관계를 판단하려면 별도 근거가 필요하다. 열 이름과 대소문자는 프로젝트의 SQLite 스키마를 따른다. [UCI 원자료 설명](https://archive.ics.uci.edu/dataset/791/metropt%2B3%2Bdataset) · [SQLite 스키마](../db_table/schema.sql)

| 파일 | 직접 열어 볼 내용 |
|---|---|
| [compose.yaml](compose.yaml) | GraphDB 버전, 로컬 포트, 데이터 보관 볼륨 |
| [repository.ttl](repository.ttl) | 저장소 이름 `metropt3`과 추론 설정 |
| [sensors.ttl](sensors.ttl) | 아날로그 7개와 디지털 8개의 설비 관계, 의미, SQLite 열 |
| [channels.rq](channels.rq) | 등록한 설비와 채널을 읽는 SPARQL 조회문 |

## 2. Mac에서 서버 실행하기

터미널에서 **`metropt_demo` 폴더**를 연 상태로 실행한다. 아래 실습은 이후에도 `graphdb` 폴더 안에서 진행한다.

```sh
cd graphdb
docker desktop start
docker compose up -d
docker compose ps
```

브라우저에서 [GraphDB Workbench](http://127.0.0.1:7200/)를 연다. 준비 상태는 터미널에서도 확인할 수 있다.

```sh
curl -fsS http://127.0.0.1:7200/rest/repositories
```

새 서버에서 `[]`가 나오면 저장소를 만들 준비가 된 것이다. 시작 직후 응답이 없으면 `docker compose logs --tail=30 graphdb`로 기동 상태를 확인한 후 다시 조회한다. 첫 실행에는 공식 이미지 다운로드가 필요하다. 폐쇄망 Mac에는 인터넷이 되는 **같은 CPU 아키텍처**의 머신에서 `docker pull ontotext/graphdb:10.8.11` 후 `docker save -o graphdb-10.8.11.tar ontotext/graphdb:10.8.11`로 이미지를 준비해 반입하고, `docker load -i graphdb-10.8.11.tar` 후 실행한다.

## 3. 저장소 만들고 센서 등록하기

이 프로젝트가 이미 설정된 Mac이면 저장소 목록에 `metropt3`가 보인다. 그 경우 바로 센서 조회로 넘어갈 수 있다. 새 환경에서는 아래 명령으로 **한 번** 생성한다.

```sh
curl -fsS -F 'config=@repository.ttl' http://127.0.0.1:7200/rest/repositories
```

다음 명령은 센서 관계를 저장소 안의 **`urn:metropt3:catalog`라는 이름의 그래프**에 넣는다. 같은 파일을 다시 등록해도 동일한 RDF 문장은 한 번만 저장된다. 수정한 파일에서 지운 문장은 기존 그래프에 남으므로, 기존 관계를 교체할 때는 해당 문장을 지정해 수정한다.

```sh
curl -fsS -H 'Content-Type: text/turtle' --data-binary @sensors.ttl \
  'http://127.0.0.1:7200/repositories/metropt3/statements?context=%3Curn%3Ametropt3%3Acatalog%3E'
```

등록 명령은 성공하면 빈 응답을 줄 수 있다. 결과는 다음 단계에서 확인한다. [GraphDB 저장소 생성 API](https://graphdb.ontotext.com/documentation/10.8/manage-repos-with-restapi.html)

## 4. Workbench에서 직접 조회하기

Workbench에서 저장소 **metropt3**를 선택하고 **SPARQL** 메뉴를 연다. 아래 문장을 붙여넣고 실행(▶)하면 모터와 연결된 채널을 조회한다.

```sparql
PREFIX metro: <urn:metropt3:>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?meaning ?unit ?table ?column
FROM <urn:metropt3:catalog>
WHERE {
  metro:Motor metro:hasChannel ?channel .
  ?channel rdfs:label ?meaning ; metro:unit ?unit ; metro:sqliteColumn ?column .
  metro:SensorCatalog metro:sqliteTable ?table .
}
```

기대 결과는 **3상 모터 한 상의 전류 / A / raw_sensor_data / Motor_current** 한 행이다. 이번에는 `metro:Motor`를 `metro:PneumaticPanel`로 바꿔 실행해 보자. **공압 패널 압력 / bar / raw_sensor_data / TP3**가 나온다.

전체 목록은 [channels.rq](channels.rq)의 내용을 같은 창에서 실행하거나 아래 명령으로 조회한다. 기대 결과는 15행이다. 디지털 채널의 단위 칸은 비어 있다.

```sh
curl -fsS -H 'Accept: text/csv' --data-urlencode 'query@channels.rq' \
  http://127.0.0.1:7200/repositories/metropt3
```

## 5. 같은 센서의 실제값 확인하기

방금 얻은 테이블과 열로 SQLite의 실제 전류값을 읽는다. 예시는 09:20 점검 시각까지 들어온 최근 관측 3건을 조회한다.

```sh
sqlite3 -readonly -header -column ../db_table/metropt_demo.sqlite3 \
  "SELECT timestamp, Motor_current FROM raw_sensor_data
   WHERE timestamp <= '2020-05-30 09:20:00' ORDER BY timestamp DESC LIMIT 3;"
```

여기까지가 수동 연결 실습이다. GraphDB에서는 **어디를 조회할지**, SQLite에서는 **그때 얼마였는지** 확인했다. CNN 점수와 점검별 이벤트 이력도 기존 SQLite에 있다.

## 6. 종료와 재실행

```sh
docker compose stop
docker compose up -d
```

같은 Compose 파일로 재실행하면 `graphdb-data` 볼륨에 보관된 저장소를 다시 연다. **4단계 조회**를 반복하면 등록 상태를 확인할 수 있다.
