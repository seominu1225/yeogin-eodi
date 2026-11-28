"""조사 고르기 (받침 유무) 테스트."""
from view.style import josa, josa_ieyo


def test_josa_hangul_digits_quotes():
    assert josa("'광장시장'", "을를") == "'광장시장'을"
    assert josa("'롯데월드타워'", "을를") == "'롯데월드타워'를"
    assert josa("사진 2", "이가") == "사진 2가"
    assert josa("사진 1", "과와") == "사진 1과"
    assert josa("사진 10", "을를") == "사진 10을"      # 십 → 받침 있음 (0을 '영'으로 읽어도 받침)
    assert josa("'GYRO SWING'", "을를") == "'GYRO SWING'을(를)"   # 영어는 둘 다 적는다
    assert josa("'경복궁'", "으로") == "'경복궁'으로"
    assert josa("'롯데월드몰'", "으로") == "'롯데월드몰'로"      # ㄹ 받침
    assert josa("'N서울타워'", "으로") == "'N서울타워'로"
    assert josa_ieyo("경복궁") == "경복궁이에요"
