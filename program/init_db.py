from database import DB_FILE, read_demo_rows, prepare_database


def main() -> None:
    history_rows, _ = read_demo_rows()
    prepare_database(history_rows)
    print(f"DB 준비 완료: {DB_FILE} (기존 수집 데이터와 이력 보존)")
    print("재생 대기 데이터: CSV 스트리밍 준비")


if __name__ == "__main__":
    main()

