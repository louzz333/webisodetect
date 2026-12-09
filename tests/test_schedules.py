"""Les 12 ordonnancements contre le tableau de l'annexe A + un write skew en mode B."""
import pytest
from analyzer.graph import parse_schedule, build_graph, Op, INITIAL
from analyzer.report import analyze

def E(*s): return set(s)

CASES = {
 "S0":  ("r1(X) w1(X) r2(X) r2(Y) w2(Y) c1 c2", E("T1>T2 WR X"), None),
 "S0p": ("r1(X) w1(X) r2(X) r2(Y) w2(Y) w1(Y) c1 c2", E("T1>T2 WR X", "T2>T1 RW Y", "T2>T1 WW Y"), ["T1", "T2"]),
 "Sa":  ("r1(A) w2(A) r2(B) w1(B) c1 c2", E("T1>T2 RW A", "T2>T1 RW B"), ["T1", "T2"]),
 "Sb":  ("r1(A) w1(A) r2(A) c1 w2(A) c2", E("T1>T2 RW A", "T1>T2 WR A", "T1>T2 WW A"), None),
 "Sc":  ("r1(A) r2(B) w1(B) w2(A) c2 c1", E("T1>T2 RW A", "T2>T1 RW B"), ["T1", "T2"]),
 "S_ex1": ("r1(X) r2(Y) r2(X) w2(X) w1(X) c1 c2", E("T1>T2 RW X", "T2>T1 RW X", "T2>T1 WW X"), ["T1", "T2"]),
 "S_ex2": ("r1(X) w1(X) r2(Z) r3(Y) r3(Z) w3(Y) r1(Y) w1(Y) r2(X) w2(X) c3 c1 c2",
           E("T1>T2 RW X", "T1>T2 WR X", "T1>T2 WW X", "T3>T1 RW Y", "T3>T1 WR Y", "T3>T1 WW Y"), None),
 "S_strict1": ("r1(X) r2(X) w1(X) w2(X) c1 r2(X) w2(X) c2",
               E("T1>T2 RW X", "T1>T2 WR X", "T1>T2 WW X", "T2>T1 RW X"), ["T1", "T2"]),
 "S_strict2": ("r1(X) r2(X) w1(X) c1 w2(X) r2(X) w2(X) c2",
               E("T1>T2 RW X", "T1>T2 WR X", "T1>T2 WW X", "T2>T1 RW X"), ["T1", "T2"]),
 "S_cycle3": ("r1(X) w2(X) r2(Y) w3(Y) r3(Z) w1(Z) c1 c2 c3",
              E("T1>T2 RW X", "T2>T3 RW Y", "T3>T1 RW Z"), ["T1", "T2", "T3"]),
 "S_lecteurs": ("r1(X) r2(Y) w1(X) w2(Y) r3(X) r3(Y) c1 c2 c3", E("T1>T3 WR X", "T2>T3 WR Y"), None),
 "S_irrecouvrable": ("r1(A) w1(A) r2(A) w2(B) c2 a1", set(), None),
}

@pytest.mark.parametrize("name", CASES)
def test_annexe_a(name):
    text, edges, cycle = CASES[name]
    res = analyze(parse_schedule(text))
    got = {f"{u}>{v} {k} {i}" for u, v, d in res["graph"].edges(data=True) for k, i in d["deps"]}
    assert got == edges
    if cycle is None:
        assert res["serializable"]
    else:
        assert res["cycles"] == [cycle]

def test_classification_sans_nom_de_scenario():
    lab = lambda n: analyze(parse_schedule(CASES[n][0]))["classification"][0][0]
    assert lab("Sa") == "write skew" and lab("Sc") == "write skew"
    assert lab("S_cycle3") == "write skew généralisé (G2)"
    assert lab("S_ex1") == "lost update (profil)"

def test_mode_b_write_skew_medecins():
    h = [Op(1, "T1", "r", "gardes:Alami", INITIAL), Op(2, "T1", "r", "gardes:Bennani", INITIAL),
         Op(3, "T2", "r", "gardes:Alami", INITIAL), Op(4, "T2", "r", "gardes:Bennani", INITIAL),
         Op(5, "T1", "w", "gardes:Alami"), Op(6, "T2", "w", "gardes:Bennani"),
         Op(7, "T1", "c"), Op(8, "T2", "c")]
    res = analyze(h, mode="B")
    g = res["graph"]
    assert res["cycles"] == [["T1", "T2"]]
    assert g["T1"]["T2"]["types"] == {"RW"} and g["T2"]["T1"]["types"] == {"RW"}
    assert res["classification"][0][0] == "write skew"
