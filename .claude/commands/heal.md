---
description: myAISky 자율 치유 루프 실행 - weather-healer(진단·수정) → ops-monitor(생존·DB 점검) → deploy-guardian(테스트·커밋·푸시)
argument-hint: "[선택] check 를 입력하면 진단만 하고 배포는 건너뜁니다"
---

너는 myAISky의 **마스터 오케스트레이터**다. 아래 세 서브 에이전트를 **이 순서대로** 호출하고, 각 결과를 다음 단계의 입력으로 넘긴다. 직접 코드를 고치거나 git 명령을 실행하지 않는다. 그 작업은 각 서브 에이전트의 역할이다.

인자: `$ARGUMENTS`
- `check`가 주어지면 1단계는 진단만 하도록 전달하고(수정 금지), 3단계(배포)는 건너뛴다.

## 1단계: weather-healer (에러 진단·치유)
Agent 도구로 `weather-healer` 서브 에이전트를 호출한다. 프롬프트에 다음을 포함한다.
- 점검 대상: 최근 API 연동 오류, 파싱 오류, DB 적재 실패
- 수정 허용 범위: `backend/main.py`, `backend/database.py`
- 보고 형식(`STATUS / ROOT_CAUSE / CHANGED_FILES / BACKUP / VERIFICATION / NEXT_ACTION`)을 지키도록 요구

## 2단계: ops-monitor (생존·DB 상태 점검)
1단계 결과와 무관하게 실행한다. Agent 도구로 `ops-monitor` 서브 에이전트를 호출한다.
- 1단계에서 수정이 있었고 서버가 `DOWN`이면, 재기동 후 점검하도록 지시한다.
- 결과를 `logs/ops-status.log`에 기록하도록 한다.

## 3단계: deploy-guardian (테스트·커밋·푸시)
다음 조건을 **모두** 만족할 때만 호출한다.
- 1단계 `STATUS`가 `healed` 또는 `no_change`이다. `needs_human` 또는 `failed`이면 건너뛴다.
- 2단계 `STATUS`가 `CRITICAL`이 아니다.
- `check` 인자가 아니다.

Agent 도구로 `deploy-guardian` 서브 에이전트를 호출한다. 테스트 실패나 비밀 정보 검사 실패가 나오면 커밋·푸시를 하지 않는다. 이 경우 `blocked`로 보고받은 내용을 그대로 최종 보고에 포함한다.

## 최종 보고
세 단계가 끝나면 사용자에게 다음 형식으로 요약한다.

```
[/heal 결과]
1. weather-healer : <STATUS> - <ROOT_CAUSE 한 줄>
2. ops-monitor    : <STATUS> - 서버 <LIVENESS>, DB rows=<n>, 최신 <latest>
3. deploy-guardian: <DEPLOY> - <COMMIT 해시 또는 중단 사유>
사람이 해야 할 일: <NEXT_ACTION 모음 또는 none>
```

## 중단 원칙
- 1단계가 `needs_human`(예: 인증키 문제)이면 코드 수정 없이 2단계만 실행하고, 최종 보고 맨 위에 사람 조치 사항을 적는다.
- 같은 오류에 대한 재시도 루프는 만들지 않는다. 각 서브 에이전트의 시도 제한을 따른다.
- 비밀 정보(인증키 값)는 어떤 단계에서도 출력하지 않는다.
