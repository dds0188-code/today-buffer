# 오늘의 한식뷔페

지정된 세 채널의 **당일 점심 메뉴만** 보여주는 무료 정적 대시보드입니다.

- 에이스한식뷔페: https://www.instagram.com/acekoreanbuffet/
- 밥프로: https://www.instagram.com/bab_pro_/
- 엄마의부엌: http://pf.kakao.com/_jceEn

## 날짜 검증 규칙
- 날짜 기준은 Asia/Seoul.
- `data/today.json`의 `date`가 오늘과 다르면 오늘 메뉴를 표시하지 않습니다.
- 확인 표시 조건: `status: "confirmed"`, `post_date`가 오늘 날짜와 일치, `menu`가 비어 있지 않음.
- 게시일을 검증하지 못하면 과거 메뉴를 재사용하지 않습니다.

## 배포
저장소 Settings → Pages → Build and deployment에서 GitHub Actions를 선택합니다. `.github/workflows/pages.yml`이 main 변경 시 배포를 실행합니다.

## 자동 수집 제한
현재 버전은 대시보드와 날짜 검증 구조이며 자동 게시물 수집은 아직 연결되지 않았습니다. 공개 Instagram/Kakao 채널에서 타 계정 게시물의 날짜와 본문을 안정적으로 가져오는 공식 공개 API 접근이 보장되지 않으므로, 날짜를 검증하지 못한 메뉴는 미확인으로 유지합니다.
