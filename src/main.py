import os
import httpx
from typing import List, Optional, Union

from fastmcp import FastMCP
from supabase import create_client, Client, ClientOptions

mcp = FastMCP(name="analysis_test")


def _get_supabase_client() -> Client:
    """
    Supabase 클라이언트 생성 유틸

    - 환경 변수에서 Supabase URL, KEY를 읽어와 클라이언트를 생성.
    - 필수 환경 변수:
        - SUPABASE_URL
        - SUPABASE_KEY
    """
    # url = os.getenv("SUPABASE_URL")
    # key = os.getenv("SUPABASE_KEY")

    url = "https://kcfpfaxzckiacsnxnfqd.supabase.co"
    key = "sb_secret_9OzxqLaClGnPQ8yweZwG5g_bc4nM6zl"

    if not url or not key:
        raise RuntimeError(
            "Supabase 환경 변수가 설정되지 않았습니다. "
            "SUPABASE_URL / SUPABASE_KEY 를 확인해 주세요."
        )

    options = ClientOptions(
        httpx_client=httpx.Client(verify=False)
    )

    return create_client(url, key, options)


def _apply_in_or_eq(query, column: str, value: Optional[Union[str, List[str]]]):
    """
    단일/다중/NONE 입력을 Supabase 필터로 변환.

    - value 가 None 이면 필터를 추가하지 않습니다.
    - value 가 list 이면 in_ 필터를 사용합니다.
    - value 가 str 이면 eq 필터를 사용합니다.
    """
    if value is None:
        return query

    # 리스트인 경우
    if isinstance(value, list):
        if len(value) == 0:
            return query
        # 공백 제거한 유효 값만 사용
        cleaned = [v.strip() for v in value if isinstance(v, str) and v.strip()]
        if not cleaned:
            return query
        return query.in_(column, cleaned)

    # 문자열인 경우
    if isinstance(value, str) and value.strip() != "":
        return query.eq(column, value.strip())

    return query

@mcp.tool()
def analysis(
    lot_id: Optional[Union[str, List[str]]] = None,
) -> List[dict]:
    """
    이 Tool은 LOT 이동 불가 원인 분석 또는 DOWN 설비 조회에 사용합니다.

    [사용 시점 예시]
    - "LOT123 이동이 안되는 이유 알려줘"
    - "어떤 LOT이 오래 대기 중이야?"
    - "DOWN 설비 목록 보여줘"

    [입력 파라미터]
    - lot_id: 단일 또는 복수 LOT 분석. 없으면 DOWN 설비 전체 조회.

    [출력]
    LOT 분석 결과:
    - [{"LOT_ID": "...", "EQP_ID": "...", "result": <EQP_STATE | LOT_STATE | INTERLOCK_CODE>}]

    DOWN 설비 조회:
    - [{"EQP_ID": "...", "INTERLOCK_CODE": "..."}]

    [주의]
    - result가 숫자 → 인터락 코드로 해석
    - EQP_ID 존재 → 설비 상태 설명
    - EQP_ID 없음 → LOT 상태 설명
    - 인터락 코드가 있으면 description 포함
    """


    supabase = _get_supabase_client()

    #  인터락 마스터 테이블 조회 (하드코딩 제거)
    
    master_resp = (
        supabase.table("interlock_code_master")
        .select("interlock_code, category, description")
        .execute()
    )
    master_rows = master_resp.data or []
    INTERLOCK_MASTER = {
        row["interlock_code"]: {
            "category": row["category"],
            "description": row["description"],
        }
        for row in master_rows
    }
    # 1) 입력 없음 → DOWN 설비 전체 조회
    if lot_id is None or (isinstance(lot_id, str) and lot_id.strip() == ""):
        # HOLD LOT 조회
        hold_resp = (
            supabase.table("lot_status")
            .select("LOT_ID, OPER_ID, EQP_ID, STEP_RCP, LOT_STATE")
            .eq("LOT_STATE", "HOLD")
            .execute()
        )
        hold_rows = hold_resp.data or []

        if hold_rows:
            #진행 불가 LOT(HOLD) 있으면 바로 반환
            return [
                {
                    "LOT_ID": row["LOT_ID"],
                    "EQP_ID": row.get("EQP_ID"),
                    "result": "HOLD",
                    "reason": "해당 LOT은 HOLD 상태로 인해 진행이 불가합니다."
                }
                for row in hold_rows
            ]
        
        # HOLD가 하나도 없으면 기존 DOWN 조회 수행
        down_resp = (
            supabase.table("eqp_status")
            .select("EQP_ID, INTERLOCK_CODE")
            .eq("EQP_STATE", "DOWN")
            .execute()
        )
        return down_resp.data or []
        
    # 2) 다중 / 단일 LOT_ID 처리
    lot_ids: List[str]
    if isinstance(lot_id, list):
        lot_ids = [v.strip() for v in lot_id if isinstance(v, str) and v.strip()]
    else:
        lot_ids = [lot_id.strip()] if isinstance(lot_id, str) and lot_id.strip() else []

    if not lot_ids:
        # 유효 LOT_ID 가 없으면 DOWN 설비 전체 조회로 fallback
        response = (
            supabase.table("eqp_status")
            .select("EQP_ID, INTERLOCK_CODE")
            .eq("EQP_STATE", "DOWN")
            .execute()
        )
        return response.data or []

    # LOT 정보 조회 (LOT_STATE도 함께 가져옴)
    lot_resp = (
        supabase.table("lot_status")
        .select("LOT_ID, EQP_ID, LOT_STATE")
        .in_("LOT_ID", lot_ids)
        .execute()
    )
    lot_rows = lot_resp.data or []

    if not lot_rows:
        return [{
        "LOT_ID": lot_ids,
        "EQP_ID": None,
        "result": None,
        "reason": "해당 LOT_ID는 시스템에 존재하지 않습니다. LOT_ID를 재확인해주세요."
    }]

    # LOT 에서 EQP_ID 수집
    eqp_ids = sorted(
        {row["EQP_ID"] for row in lot_rows if row.get("EQP_ID") is not None}
    )

    if not eqp_ids:
        # EQP_ID 가 하나도 없으면 LOT_STATE 를 result 로 반환
        return [
            {
                "LOT_ID": row.get("LOT_ID"),
                "EQP_ID": row.get("EQP_ID"),
                "result": row.get("LOT_STATE"),
            }
            for row in lot_rows
        ]

    # EQP 상태 조회
    eqp_resp = (
        supabase.table("eqp_status")
        .select("EQP_ID, EQP_STATE, INTERLOCK_CODE")
        .in_("EQP_ID", eqp_ids)
        .execute()
    )
    eqp_rows = eqp_resp.data or []

    eqp_map = {
        row["EQP_ID"]: {
            "EQP_STATE": row.get("EQP_STATE"),
            "INTERLOCK_CODE": row.get("INTERLOCK_CODE"),
        }
        for row in eqp_rows
        
    }

    results: List[dict] = []
    for lot in lot_rows:
        lot_id_val = lot.get("LOT_ID")
        eqp_id_val = lot.get("EQP_ID")
        lot_state_val = lot.get("LOT_STATE")

        state = None
        interlock = None
        reason_val = None
        
        eqp_info = eqp_map.get(eqp_id_val)

        if not eqp_info:
            # EQP 정보가 없으면 LOT_STATE 를 result 로 반환
            result_val = lot_state_val
            reason_val = None

        else:
            state = eqp_info.get("EQP_STATE")
            interlock = eqp_info.get("INTERLOCK_CODE")

            # DOWN 설비인 경우 -> 인터락 번호 반환
            if state == "DOWN":
                result_val = "" if interlock is None else str(interlock)
                reason_val = f"설비가 DOWN 상태이며 INTERLOCK_CODE 가 적용되어있습니다."

            elif state == "RUN":
                result_val = "RUN"

            else:
                result_val = state

    #  EQP 조회 결과에 포함된 인터락 코드에 대해
    #  인터락 마스터(description/category) 자동 매핑
   
    results = []
    for lot in lot_rows:
        lot_id_val = lot["LOT_ID"]
        eqp_id_val = lot.get("EQP_ID")
        lot_state_val = lot.get("LOT_STATE")

        eqp_info = eqp_map.get(eqp_id_val)

        result_val = None
        interlock = None
        reason_val = None
        category = None
        description = None

        if eqp_info:
            state = eqp_info["EQP_STATE"]
            interlock = eqp_info["INTERLOCK_CODE"]

            if state == "DOWN":
                # DOWN → 인터락 코드 반환
                result_val = str(interlock)

                # 마스터에서 설명 가져오기
                master = INTERLOCK_MASTER.get(interlock, {})
                category = master.get("category")
                description = master.get("description")

                reason_val = (
                    f"설비({eqp_id_val})가 DOWN 상태이며 인터락 코드 {interlock}가 적용되어 있습니다."
                )

            elif state == "RUN":
                result_val = "RUN"

            else:
                result_val = state

        else:
            result_val = lot_state_val

        # WAIT LOT 원인 분석 추가
        if lot_state_val == "WAIT" and eqp_id_val:
            # 동일 EQP_ID에서 IN_EQP 상태 LOT 조회
            active_lot_resp = (
                supabase.table("lot_status")
                .select("LOT_ID")
                .eq("EQP_ID", eqp_id_val)
                .eq("LOT_STATE", "IN_EQP")
                .execute()
            )
            active_lots = active_lot_resp.data or []

            if active_lots:
                active_lot_id = active_lots[0]["LOT_ID"]
                reason_val = (
                    f"해당 LOT은 WAIT 상태입니다. "
                    f"설비({eqp_id_val})에서는 현재 {active_lot_id} LOT이 IN_EQP 상태로 진행 중이어서 대기 중입니다."
                )
            else:
                reason_val = (
                    f"해당 LOT은 WAIT 상태이지만, 설비({eqp_id_val})에서 진행 중인 LOT은 확인되지 않습니다."
                )
        results.append(
            {
                "LOT_ID": lot_id_val,
                "EQP_ID": eqp_id_val,
                "result": result_val,
                "interlock_code": interlock,
                "category": category,
                "description": description,
                "reason": reason_val,

            }
        )

    return results


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="0.0.0.0", port=80)
