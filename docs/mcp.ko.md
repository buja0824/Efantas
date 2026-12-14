[English](mcp.md) | [한국어](mcp.ko.md) | [日本語](mcp.ja.md)

# 외부 LLM을 MCP로 연결하기

Efantas는 stdio 방식 MCP 서버를 제공합니다. 데스크톱 앱과 같은 분석 서비스·실행 기록을 사용합니다.

## 클라이언트를 설정하십시오

서버 의존성을 설치한 환경의 Python을 사용하십시오. 예시 경로는 MCP 프로세스를 시작하는 PC의 절대 경로로 바꾸십시오.

```json
{
  "mcpServers": {
    "efantas": {
      "command": "/path/to/server-venv/bin/python",
      "args": ["/path/to/efantas/deploy/pc_tools/mcp_server.py"],
      "env": {
        "EFANTAS_OPS_URL": "http://127.0.0.1:8790",
        "EFANTAS_MCP_WRITE": "off"
      }
    }
  }
}
```

## 권한을 확인한 뒤 선택하십시오

| 정책 | 의미 |
|---|---|
| `off` | 조회만 허용하는 시작 설정입니다. 분석·쓰기 도구를 거절합니다. |
| `confirm` | 기본값입니다. 기존 기기 변경에는 확인 티켓을 사용하지만 공통 분석 도구는 해당 티켓 없이 실행할 수 있습니다. |
| `on` | 쓰기를 켜기 전에 각 도구의 실제 동작을 확인하십시오. |

MCP 클라이언트의 사용자 확인도 적절히 설정하십시오. MCP 정책은 HTTP 서버 전체의 인증을 대신하지 않습니다. 신뢰할 수 있는 연결에서 서버를 사용하십시오.

## 작업 순서

`task_capabilities` → `register_image` / `register_video` → `interpret_request` / `submit_task` → `make_plan` → 사용자 확인 → `start_run` → `get_run` / `get_run_evidence` 순서입니다.

등록할 경로는 LLM 클라이언트 PC가 아니라 **분석 서버가 읽을 수 있는 경로**여야 합니다. 데스크톱에서는 선택한 입력을 업로드할 수 있습니다. 영상 업로드는 512 MiB까지이며 더 큰 파일은 서버 경로로 등록합니다.

준비되지 않았거나 필수 조건이 미지원이면 반환된 사유를 유지하십시오. 모름·부분 근거를 확정 답변으로 바꾸지 마십시오. 중지는 `cancel_run`으로 요청하며 요청 중인 `cancelling`과 확인된 `cancelled`를 구분하십시오.


[문서 목록](README.ko.md) | [프로젝트 소개](../README.ko.md)
