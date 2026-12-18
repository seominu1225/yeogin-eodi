"""외부 API 오류를 종류별로 나눠 화면에 알기 쉬운 문장으로 보여주기 위한 예외."""
from __future__ import annotations

from core.config import is_public_deploy

# 오류 종류 → 사용자에게 보여줄 문장 틀
_MESSAGES = {
    "no_key": "{api} 키가 설정되어 있지 않아요(.env 또는 Streamlit Secrets). 키를 넣거나 데모 모드로 체험해 보세요.",
    "invalid_key": "{api} 키가 잘못되었어요. .env(또는 Streamlit Secrets)의 키를 확인하거나 데모 모드로 체험해 보세요.",
    "quota": "{api} 오늘 사용량을 다 썼어요. 내일 다시 시도하거나 데모 모드를 써 보세요.",
    "ip": "{api}에 이 컴퓨터의 IP가 등록되지 않았어요. 개발자 사이트에서 IP를 등록해 주세요.",
    "key_or_ip": "{api} 인증에 실패했어요. 키가 맞는지, 이 컴퓨터의 IP가 등록되어 있는지 확인해 주세요. (그동안은 추정값으로 보여드려요)",
    "network": "인터넷 연결을 확인해 주세요. ({api}에 연결하지 못했어요)",
    "offline": "데모 모드에서는 저장된 예시 결과만 보여드려요. ({api}를 새로 부르지 않아요)",
    "unknown": "{api} 요청 중 문제가 생겼어요.",
    "daily_limit": "오늘 이 사이트에서 쓸 수 있는 {api} 조회 횟수를 다 썼어요. 내일 다시 오거나 사이드바의 '데모 모드로 체험하기'를 눌러 보세요.",
}
# 공개 사이트(Streamlit Community Cloud)의 방문자에게는 키·IP 설정 이야기 대신 이렇게 알린다
_PUBLIC_MESSAGES = {
    "no_key": "이 사이트에는 {api} 키가 설정되어 있지 않아 이 기능을 쓸 수 없어요. 사이드바의 '데모 모드로 체험하기'를 눌러 보세요.",
    "invalid_key": "이 사이트의 {api} 설정에 문제가 있어 이 기능을 쓸 수 없어요. 사이드바의 '데모 모드로 체험하기'를 눌러 보세요.",
    "ip": "이 사이트에서는 {api}를 쓸 수 없어요. 사이드바의 '데모 모드로 체험하기'를 눌러 보세요.",
    # ODsay는 호출하는 서버의 IP를 미리 등록해야 하는데, Community Cloud의 IP는 정해져 있지 않다
    "key_or_ip": "이 사이트에서는 {api} 대중교통 길찾기를 쓸 수 없어서, 직선거리로 계산한 추정값을 보여드려요. "
                 "(데모 모드에서는 미리 저장한 실제 대중교통 정보를 볼 수 있어요)",
}


class ApiError(Exception):
    """외부 API 호출 실패.

    kind: "no_key" | "invalid_key" | "quota" | "ip" | "key_or_ip" | "network" | "offline" | "daily_limit" | "unknown"
    api:  화면에 보여줄 API 이름 (예: "카카오 로컬")
    """

    def __init__(self, kind: str, api: str, detail: str = ""):
        self.kind = kind
        self.api = api
        self.detail = detail
        super().__init__(f"[{api}/{kind}] {detail}")

    @property
    def user_message(self) -> str:
        """사용자에게 보여줄 한국어 문장."""
        table = {**_MESSAGES, **_PUBLIC_MESSAGES} if is_public_deploy() else _MESSAGES
        return table.get(self.kind, _MESSAGES["unknown"]).format(api=self.api)
