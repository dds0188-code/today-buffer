# 오늘의 한식뷔페

지정된 세 채널의 **당일 점심 메뉴만** 확인하는 무료 GitHub Pages 대시보드입니다.

- 에이스한식뷔페: https://www.instagram.com/acekoreanbuffet/
- 밥프로: https://www.instagram.com/bab_pro_/
- 엄마의부엌: https://pf.kakao.com/_jceEn/

## 자동 실행
- GitHub Actions가 매일 **한국시간 오전 9시 30분**에 실행됩니다. (UTC 00:30)
- 대시보드 데이터는 `data/today.json`에 기록되고, 수집 후 Pages도 배포합니다.
- 수동 실행: 저장소의 Actions → **Collect today's lunch menus** → Run workflow.

## 날짜 검증 규칙
- 날짜 기준은 Asia/Seoul.
- 오늘 날짜가 확인된 게시물만 `status: "confirmed"`로 기록합니다.
- 오늘 게시물인지 확인할 수 없거나 메뉴 본문을 찾지 못하면 `unknown`으로 유지합니다.
- 전날/과거 메뉴를 오늘 메뉴로 재사용하지 않습니다.

## 플랫폼 접근 제한
- **카카오 채널**: 공개 게시물 페이지에서 날짜와 메뉴 텍스트가 함께 확인될 때만 기록합니다. 페이지 구조가 바뀌거나 접근이 막히면 미확인으로 남깁니다.
- **Instagram 두 계정**: Meta의 공식 API는 계정 소유자의 승인 없이 임의의 타 계정 게시물 본문을 일반적으로 제공하지 않습니다. 따라서 로그인 우회나 무단 스크래핑을 하지 않고 현재는 미확인으로 표시합니다. 계정 운영자의 승인된 API 접근 또는 게시물 전달 경로가 마련되면 연결할 수 있습니다.

## 무료 운영
GitHub Pages와 공개 저장소용 GitHub Actions를 사용합니다. 유료 수집 API는 사용하지 않습니다.
