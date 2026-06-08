# ============================================================
# data/gsheets.py - Google Sheets 연동
# ============================================================
import streamlit as st
import gspread
import pandas as pd
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

@st.cache_resource(show_spinner=False)
def get_client():
    creds = Credentials.from_service_account_info(
        st.secrets["gcp_service_account"], scopes=SCOPES
    )
    return gspread.authorize(creds)


def _get_or_create_sheet(sheet_name: str):
    client = get_client()
    wb = client.open(st.secrets["sheets"]["spreadsheet_name"])
    try:
        return wb.worksheet(sheet_name)
    except gspread.WorksheetNotFound:
        return wb.add_worksheet(title=sheet_name, rows=2000, cols=30)


@st.cache_data(ttl=300, show_spinner=False)
def read_sheet(sheet_name: str) -> pd.DataFrame:
    """
    get_all_values() 로 읽어 빈 헤더 중복 오류를 우회.
    300초(5분) 캐시로 Quota 초과 방지.
    """
    try:
        ws = _get_or_create_sheet(sheet_name)
        all_values = ws.get_all_values()

        if not all_values:
            return pd.DataFrame()

        headers = all_values[0]
        rows    = all_values[1:] if len(all_values) > 1 else []

        df = pd.DataFrame(rows, columns=headers)

        # 빈 헤더 컬럼 제거 ('' 중복 원인)
        df = df.loc[:, df.columns.str.strip() != '']

        # 모든 값이 빈 행 제거
        df = df.replace('', pd.NA).dropna(how='all').fillna('')

        return df

    except Exception as e:
        st.warning(f"📋 시트 읽기 오류 [{sheet_name}]: {e}")
        return pd.DataFrame()


def write_sheet(sheet_name: str, df: pd.DataFrame):
    try:
        ws = _get_or_create_sheet(sheet_name)
        ws.clear()
        if df.empty:
            return
        ws.update([df.columns.tolist()] + df.astype(str).values.tolist())
    except Exception as e:
        st.error(f"📋 시트 쓰기 오류 [{sheet_name}]: {e}")


def append_row(sheet_name: str, row: dict):
    try:
        ws = _get_or_create_sheet(sheet_name)
        existing = ws.get_all_values()
        if not existing:
            ws.append_row(list(row.keys()))
        ws.append_row([str(v) for v in row.values()])
    except Exception as e:
        st.error(f"📋 행 추가 오류 [{sheet_name}]: {e}")


def read_setting(key: str, default=None):
    """설정 시트에서 특정 키 값 읽기 (캐시된 read_sheet 활용)"""
    df = read_sheet("설정")
    if df.empty or "key" not in df.columns:
        return default
    row = df[df["key"] == key]
    if row.empty:
        return default
    return row.iloc[0]["value"]


def write_setting(key: str, value):
    """설정 시트에 키-값 저장 후 캐시 초기화"""
    df = read_sheet("설정")
    if df.empty or "key" not in df.columns:
        df = pd.DataFrame(columns=["key", "value"])

    if key in df["key"].values:
        df.loc[df["key"] == key, "value"] = str(value)
    else:
        df = pd.concat(
            [df, pd.DataFrame([{"key": key, "value": str(value)}])],
            ignore_index=True,
        )
    write_sheet("설정", df)
    # 설정 저장 후 캐시 무효화 (다음 read_setting에서 최신값 반영)
    read_sheet.clear()
