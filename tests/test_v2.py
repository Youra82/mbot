"""mbot v2 -- Tests ohne Netz und ohne Boerse (Regeln, Signal, Simulation, Live-Ablauf mit Fake-Boerse)."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from mbot.v2 import handel, regeln as R, sim
from mbot.v2.signal import buendeln, v2_signale

U = lambda s: pd.Timestamp(s, tz='UTC')


# ------------------------------------------------------------------ Hilfen
def ruhige_1h(start='2026-01-01', tage=200, preis=100.0, seed=1):
    """Ruhige 1h-Reihe (kleine Schwankung), Index = Kerzenbeginn UTC."""
    rng = np.random.default_rng(seed)
    n = tage * 24
    ix = pd.date_range(U(start), periods=n, freq='1h')
    c = preis * np.exp(np.cumsum(rng.normal(0, 0.002, n)))
    o = np.r_[preis, c[:-1]]
    h = np.maximum(o, c) * (1 + 0.001)
    lo = np.minimum(o, c) * (1 - 0.001)
    return pd.DataFrame({'open': o, 'high': h, 'low': lo, 'close': c, 'volume': 1.0}, index=ix)


def grosse_kerze(h1, tag_beginn, faktor=0.06, seite=1):
    """Macht die 1d-Kerze ab tag_beginn zu einer kraeftigen Trendkerze (gleichmaessig steigend/fallend)."""
    h1 = h1.copy()
    m = (h1.index >= tag_beginn) & (h1.index < tag_beginn + pd.Timedelta(days=1))
    p0 = h1.loc[m, 'open'].iloc[0]
    schritte = np.linspace(0, faktor, m.sum() + 1)
    o = p0 * (1 + seite * schritte[:-1])
    c = p0 * (1 + seite * schritte[1:])
    h1.loc[m, 'open'], h1.loc[m, 'close'] = o, c
    h1.loc[m, 'high'] = np.maximum(o, c) * 1.0005
    h1.loc[m, 'low'] = np.minimum(o, c) * 0.9995
    after = h1.index >= tag_beginn + pd.Timedelta(days=1)
    h1.loc[after, ['open', 'high', 'low', 'close']] *= (1 + seite * faktor)
    return h1


# ------------------------------------------------------------------ Regeln
def test_groesse_wie_live_formel():
    # frei 100, Risiko 2 % = 2 USDT, SL-Abstand 1 -> 2 Kontrakte; Hebel 10 erlaubt bis ~990 USDT/Preis
    k, g = R.groesse(100.0, 50.0, 1, 1.0, 0.01, 2, 10)
    assert g is None and k == 2.0


def test_groesse_gekappt_wird_nicht_gehandelt():
    # SL-Abstand winzig -> Groesse ueber frei x Hebel / Preis -> kein Trade (live meist von Bitget abgelehnt)
    k, g = R.groesse(100.0, 50.0, 1, 0.01, 0.01, 2, 10)
    assert k == 0.0 and 'gekappt' in g


def test_groesse_mindestmenge_und_notional():
    assert R.groesse(4.0, 50.0, 1, 1.0, 0.01, 2, 10)[1] == 'freies Guthaben < 5 USDT'
    k, g = R.groesse(10.0, 1000.0, 1, 100.0, 0.001, 3, 10)     # 0,2 USDT / 100 = 0,002 -> 2 USDT Notional
    assert k == 0.0 and 'Minimum' in g


def test_groesse_rundet_ab():
    k, _ = R.groesse(100.0, 10.0, -1, 0.3, 0.1, 1, 10)           # 2 / 0,3 = 6,67 -> 6,6
    assert k == pytest.approx(6.6)


def test_hebel_fuer():
    assert R.hebel_fuer('75') == 10 and R.hebel_fuer('5') == 5 and R.hebel_fuer(None) == 10


def test_reihenfolge_1d_vor_12h_vor_8h_dann_groesse():
    t = U('2026-03-01')
    s = [dict(zeit_schluss=t, tf='8h', gross=9.0, coin='A'), dict(zeit_schluss=t, tf='1d', gross=2.6, coin='B'),
         dict(zeit_schluss=t, tf='12h', gross=3.0, coin='C'), dict(zeit_schluss=t, tf='1d', gross=4.0, coin='D')]
    assert [x['coin'] for x in R.reihenfolge(s)] == ['D', 'B', 'C', 'A']


def test_coins_und_konstanten():
    assert len(R.COINS) == 69 and len(set(R.COINS)) == 69
    assert (R.K_SPANNE, R.SL_ATR, R.TP_ATR, R.HEBEL, R.RISIKO_PCT, R.MAX_POSITIONEN) == (2.5, 1.5, 3.0, 10, 2.0, 20)
    assert R.TIMEFRAMES == ('1d', '12h', '8h')


# ------------------------------------------------------------------ Kerzen + Signal
def test_buendeln_utc_und_unvollstaendige_weg():
    h1 = ruhige_1h(tage=3)
    h1 = h1.iloc[:-3]                                   # letzte 8h-Kerze unvollstaendig
    r8 = buendeln(h1, '8h')
    assert list(r8.index.hour[:3]) == [0, 8, 16]
    assert r8.index[-1] == U('2026-01-03 08:00')        # 16-24 Uhr fehlt teilweise -> weg
    assert r8['high'].iloc[0] == h1['high'].iloc[:8].max() and r8['close'].iloc[0] == h1['close'].iloc[7]
    assert buendeln(h1, '1d').index[-1] == U('2026-01-02')


def test_signal_auf_grosser_kerze_mit_richtung():
    h1 = grosse_kerze(ruhige_1h(tage=200), U('2026-06-10'), 0.08, seite=-1)
    s = v2_signale(buendeln(h1, '1d'), '1d')
    treffer = [x for x in s if x['zeit'] == U('2026-06-10')]
    assert treffer and treffer[0]['seite'] == -1 and treffer[0]['zeit_schluss'] == U('2026-06-11')
    assert treffer[0]['gross'] >= R.K_SPANNE


def test_kein_signal_in_den_ersten_110_kerzen():
    h1 = grosse_kerze(ruhige_1h(tage=200), U('2026-03-01'), 0.08)        # Tag 60 < 110
    assert not [x for x in v2_signale(buendeln(h1, '1d'), '1d') if x['zeit'] == U('2026-03-01')]


def test_abstand_5_kerzen():
    h1 = ruhige_1h(tage=200)
    h1 = grosse_kerze(h1, U('2026-06-10'), 0.08)
    h1 = grosse_kerze(h1, U('2026-06-12'), 0.12)                        # nur 2 Kerzen spaeter
    zeiten = [x['zeit'] for x in v2_signale(buendeln(h1, '1d'), '1d')]
    assert U('2026-06-10') in zeiten and U('2026-06-12') not in zeiten


# ------------------------------------------------------------------ Simulation
def _fein(werte):
    o, h, l = (np.array(x, float) for x in zip(*werte))
    return h, l, o


def test_ausstieg_tp_sl_und_verlust_zuerst():
    H, L, O = _fein([(100, 101, 99), (101, 107, 100)])
    assert sim.ausstieg(H, L, O, 0, 1, 100.0, 2.0, 6.0, 10)[2] == 2
    H, L, O = _fein([(100, 107, 97)])                                    # SL und TP in derselben Kerze
    j, px, art = sim.ausstieg(H, L, O, 0, 1, 100.0, 2.0, 6.0, 10)
    assert art == 1 and px == pytest.approx(98 * (1 - sim.SL_SLIP))


def test_ausstieg_liquidation_vor_dem_sl():
    # Hebel 10: Liquidation bei 9,5 % -- SL bei 12 % liegt dahinter
    H, L, O = _fein([(100, 100.5, 90)])
    j, px, art = sim.ausstieg(H, L, O, 0, 1, 100.0, 12.0, 24.0, 10)
    assert art == 3 and px == pytest.approx(90.0)


def test_ausstieg_luecke_ueber_den_sl():
    H, L, O = _fein([(100, 100.5, 99.5), (95, 96, 94)])
    j, px, art = sim.ausstieg(H, L, O, 0, 1, 100.0, 2.0, 6.0, 10)
    assert (j, art) == (1, 1) and px == pytest.approx(95 * (1 - sim.SL_SLIP))


def _tr(coin, t_in, t_out, seite=1, art=2, ref=100.0, exit_=106.0, tf='1d', gross=3.0):
    return dict(coin=coin, tf=tf, zeit_schluss=t_in - sim.VERZOEGERUNG, gross=gross, t_in=t_in, t_out=t_out, seite=seite,
                ref=ref, fill=ref, sl_abstand=2.0, tp_abstand=6.0, exit=exit_, art=art, hebel=10)


def test_konto_je_coin_eine_position_und_gebuehren():
    t = U('2026-05-01 00:01')
    tr = [_tr('AAA', t, t + pd.Timedelta(hours=5)), _tr('AAA', t + pd.Timedelta(hours=1), t + pd.Timedelta(hours=9)),
          _tr('BBB', t, t + pd.Timedelta(hours=5), seite=-1, exit_=98.0)]
    kurve, done, gruende = sim.konto(tr, 100.0, {'AAA': (2, 0.01), 'BBB': (2, 0.01)})
    assert gruende['Coin belegt'] == 1 and len(done) == 2
    a = next(d for d in done if d['coin'] == 'AAA')
    assert a['k'] == 1.0                                                  # 2 % von 100 / SL 2
    assert a['pnl'] == pytest.approx(6.0 - (100 + 106) * sim.GEBUEHR)


def test_konto_max_positionen():
    t = U('2026-05-01 00:01')
    tr = [_tr(f'C{i}', t, t + pd.Timedelta(hours=5)) for i in range(25)]
    _, done, gruende = sim.konto(tr, 1000.0, {f'C{i}': (2, 0.01) for i in range(25)})
    assert len(done) == R.MAX_POSITIONEN and gruende['max. Positionen'] == 5


def test_konto_liquidation_kostet_margin():
    t = U('2026-05-01 00:01')
    tr = [_tr('AAA', t, t + pd.Timedelta(hours=5), art=3, exit_=90.0)]
    tr[0]['sl_abstand'] = 12.0
    _, done, _ = sim.konto(tr, 1000.0, {'AAA': (2, 0.01)})
    d = done[0]
    assert d['pnl'] == pytest.approx(-(d['k'] * 100.0 / 10) - d['k'] * 100.0 * sim.GEBUEHR)


# ------------------------------------------------------------------ Live-Ablauf mit Fake-Boerse
class FakeBoerse:
    def __init__(self, frei=100.0, offen=(), max_hebel=75):
        self.frei, self.pos, self.orders, self.trig, self.max_hebel = frei, {}, [], {}, max_hebel
        self.hebel_ok = True
        for c in offen:
            self.pos[c] = {'symbol': R.symbol(c), 'side': 'long', 'contracts': 1.0, 'entryPrice': 1.0}

    def fetch_all_positions(self):
        return list(self.pos.values())

    def fetch_open_positions(self, sym):
        return [p for p in self.pos.values() if p['symbol'] == sym]

    def markt_info(self, sym):
        return 2, 0.01, self.max_hebel

    def fetch_balance_usdt(self):
        return self.frei

    def cancel_all_orders_for_symbol(self, sym):
        self.trig.pop(sym, None)

    def set_margin_mode(self, sym, mode):
        return True

    def set_leverage(self, sym, lev, mode='isolated'):
        self.lev = lev
        return self.hebel_ok

    def place_market_order(self, sym, side, k, reduce=False, margin_mode='isolated'):
        self.orders.append((sym, side, k))
        fill = 100.0 * (1.001 if side == 'buy' else 0.999)
        self.pos[R.coin_von(sym)] = {'symbol': sym, 'side': 'long' if side == 'buy' else 'short', 'contracts': k,
                                     'entryPrice': fill, 'markPrice': fill}
        self.frei -= k * fill / self.lev
        return {'id': '1'}

    def place_trigger_market_order(self, sym, side, k, preis, reduce=False):
        self.trig.setdefault(sym, []).append({'triggerPrice': preis, 'info': {}})
        return {'id': 't'}

    def fetch_open_trigger_orders(self, sym):
        return list(self.trig.get(sym, []))

    def close_position(self, sym):
        self.pos.pop(R.coin_von(sym), None)

    def letzte_geschlossene(self, sym, seit):
        return {'exit': 106.0, 'pnl': 1.5, 'zeit_ms': 0}


@pytest.fixture
def tracker(tmp_path, monkeypatch):
    monkeypatch.setattr(handel, 'tracker_dir', lambda zw: str(tmp_path / ('z' if zw else 'e')))
    monkeypatch.setattr(handel.time, 'sleep', lambda s: None)
    return tmp_path


def _signale(monkeypatch, liste):
    monkeypatch.setattr(handel.daten, 'alle_aktualisieren', lambda coins, jetzt_ms=None: {})
    monkeypatch.setattr(handel, 'signale_finden', lambda h1, grenze: R.reihenfolge(liste))


def _sig(coin, tf='1d', seite=1, gross=3.0, grenze=U('2026-12-19 00:00')):
    return dict(coin=coin, tf=tf, zeit=grenze - pd.Timedelta(hours=R.TF_STUNDEN[tf]), zeit_schluss=grenze, seite=seite,
                ref=100.0, atr=2.0, gross=gross)


def test_grenze_und_faellige_timeframes():
    assert handel.letzte_grenze(U('2026-12-19 00:00:05')) == U('2026-12-19 00:00')
    assert handel.letzte_grenze(U('2026-12-19 11:59')) == U('2026-12-19 08:00')
    assert handel.faellige_tfs(U('2026-12-19 00:00')) == ['1d', '12h', '8h']
    assert handel.faellige_tfs(U('2026-12-19 12:00')) == ['12h']
    assert handel.faellige_tfs(U('2026-12-19 16:00')) == ['8h']


def test_kerzenschluss_offen_fuer_zwilling(tracker):
    """Zwilling darf trotz Optimierung laufen, solange ein Kerzenschluss unbehandelt und <= 20 min her ist."""
    assert handel.kerzenschluss_offen(True, jetzt=U('2026-12-19 00:07:00'))
    assert handel.kerzenschluss_offen(True, jetzt=U('2026-12-19 00:20:00'))
    assert not handel.kerzenschluss_offen(True, jetzt=U('2026-12-19 00:22:00'))    # zu spaet
    assert not handel.kerzenschluss_offen(True, jetzt=U('2026-12-19 03:37:00'))    # keine Grenze in Sicht
    handel.zustand_schreiben({'letzte_grenze': U('2026-12-19 00:00').isoformat()}, True)
    assert not handel.kerzenschluss_offen(True, jetzt=U('2026-12-19 00:07:00'))    # schon behandelt
    assert handel.kerzenschluss_offen(True, jetzt=U('2026-12-19 08:07:00'))        # naechste Grenze
    assert handel.kerzenschluss_offen(False, jetzt=U('2026-12-19 00:07:00'))       # Echtgeld-Tracker getrennt


def test_handel_reihenfolge_sl_tp_ab_fuellpreis(tracker, monkeypatch):
    ex = FakeBoerse(frei=100.0)
    _signale(monkeypatch, [_sig('BBB', '8h', 1, 5.0), _sig('AAA', '1d', -1, 2.6)])
    erg = handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:00:30'),
                                 schlafen=lambda s: None)
    assert erg == ['eroeffnet', 'eroeffnet']
    assert [o[0] for o in ex.orders] == [R.symbol('AAA'), R.symbol('BBB')]      # 1d vor 8h
    assert ex.orders[0][1] == 'sell' and ex.orders[0][2] == pytest.approx(0.66)  # 2 % / (1,5 x ATR 2) = 0,667 -> 0,66
    pos = {p['coin']: p for p in handel.positionen_lesen()}
    a = pos['AAA']
    assert a['entry'] == pytest.approx(99.9) and a['sl'] == pytest.approx(99.9 + 3.0) and a['tp'] == pytest.approx(99.9 - 6.0)
    assert a['hebel'] == 10
    # zweiter Lauf zur selben Grenze handelt nichts mehr
    assert handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:15:05'),
                                  schlafen=lambda s: None) is None


def test_handel_coin_belegt_und_max_positionen(tracker, monkeypatch):
    ex = FakeBoerse(frei=1000.0, offen=['AAA'] + [f'X{i}' for i in range(18)])     # 19 offen
    _signale(monkeypatch, [_sig('AAA'), _sig('BBB'), _sig('CCC')])
    erg = handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:00:30'),
                                 schlafen=lambda s: None)
    assert erg == ['coin belegt', 'eroeffnet', 'max. positionen']


def test_handel_zu_spaet_kein_einstieg(tracker, monkeypatch):
    ex = FakeBoerse()
    _signale(monkeypatch, [_sig('AAA')])
    assert handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:25:00'),
                                  schlafen=lambda s: None) is None
    assert not ex.orders and handel.zustand_lesen()['letzte_grenze'] == U('2026-12-19 00:00').isoformat()


def test_handel_nachladen_zu_lange_kein_einstieg(tracker, monkeypatch):
    """Grenze puenktlich erreicht, aber das Kerzen-Nachladen dauert > 20 min -> kein spaeter Einstieg."""
    ex = FakeBoerse()
    _signale(monkeypatch, [_sig('AAA')])
    assert handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:00:30'),
                                  schlafen=lambda s: None, uhr=lambda: U('2026-12-19 00:24:00')) == []
    assert not ex.orders
    z = handel.zustand_lesen()
    assert z['letzte_grenze'] == U('2026-12-19 00:00').isoformat() and z['letzter_scan']['zu_spaet'] is True


def test_handel_hebel_nicht_gesetzt_kein_trade(tracker, monkeypatch):
    ex = FakeBoerse()
    ex.hebel_ok = False
    _signale(monkeypatch, [_sig('AAA')])
    assert handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:00:30'),
                                  schlafen=lambda s: None) == ['hebel']
    assert not ex.orders


def test_handel_woo_hebel_5(tracker, monkeypatch):
    ex = FakeBoerse(max_hebel=5)
    _signale(monkeypatch, [_sig('WOO')])
    handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:00:30'), schlafen=lambda s: None)
    assert ex.lev == 5 and handel.positionen_lesen()[0]['hebel'] == 5


def test_positionen_pruefen_geschlossen_und_schutz(tracker, monkeypatch):
    ex = FakeBoerse()
    _signale(monkeypatch, [_sig('AAA'), _sig('BBB', '12h')])
    handel.signale_handeln(ex, {}, handel.logging.getLogger('t'), jetzt=U('2026-12-19 00:00:30'), schlafen=lambda s: None)
    ex.pos.pop('AAA')                        # AAA an der Boerse geschlossen
    ex.trig[R.symbol('BBB')] = ex.trig[R.symbol('BBB')][:1]      # BBB: TP fehlt
    handel.positionen_pruefen(ex, {}, handel.logging.getLogger('t'))
    assert [p['coin'] for p in handel.positionen_lesen()] == ['BBB']
    assert R.symbol('AAA') not in ex.trig
    assert len(ex.trig[R.symbol('BBB')]) == 2
    assert 'v2_start' in handel.zustand_lesen()


# ------------------------------------------------------------------ Kerzenspeicher
class FakeCcxt:
    """Liefert Kerzen erst ab 'listung' (davor leer, wie Bitget vor der Listung eines Coins)."""
    def __init__(self, listung_ms, ende_ms):
        self.listung, self.ende, self.aufrufe = listung_ms, ende_ms, 0

    def fetch_ohlcv(self, sym, tf, since, limit):
        self.aufrufe += 1
        h = 3600 * 1000
        start = max(since, self.listung)
        if start >= self.ende:
            return []
        if since < self.listung and self.listung - since > limit * h:
            return []
        return [[t, 1.0, 1.1, 0.9, 1.0, 5.0] for t in range(start, min(self.ende, start + limit * h), h)]

    def milliseconds(self):
        return self.ende


def test_kerzenspeicher_coin_erst_spaeter_gelistet(tmp_path):
    from mbot.v2 import daten
    h = 3600 * 1000
    ende = int(U('2026-12-18 12:00').value // 10**6)
    listung = ende - 1000 * h
    df = daten.aktualisieren('NEU', FakeCcxt(listung, ende), ende, str(tmp_path))
    assert len(df) == 1000 and df.index[0].value // 10**6 == listung
    assert df.index[-1].value // 10**6 == ende - h                       # letzte abgeschlossene Kerze
    df2 = daten.aktualisieren('NEU', FakeCcxt(listung, ende + 3 * h), ende + 3 * h, str(tmp_path))
    assert len(df2) == 1003


def test_chart_png_und_kein_versand_ohne_telegram(tmp_path):
    import logging
    import numpy as np
    from mbot.v2 import chart
    from mbot.v2.signal import buendeln
    idx = pd.date_range('2026-01-01', periods=24 * 60, freq='1h', tz='UTC')
    c = 100 + np.cumsum(np.sin(np.arange(len(idx)) / 7.0))
    h1 = pd.DataFrame(dict(open=c, high=c + 1, low=c - 1, close=c + 0.5, volume=1.0), index=idx)
    z = buendeln(h1, '8h').index[-1]
    s = dict(tf='8h', zeit=z, seite=1, atr=1.0, ref=float(c[-1]), gross=3.0)
    assert chart.senden({}, h1, s, 'BTC', 100, 98.5, 103, 10, None, logging.getLogger()) is False
    pytest.importorskip('matplotlib')
    p = chart.png_erzeugen(chart.signal_kerzen(h1, s), s, 'BTC', 100, 98.5, 103, 10, 99.0, ziel_dir=str(tmp_path))
    assert p and os.path.getsize(p) > 10_000
