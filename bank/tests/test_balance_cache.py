"""Short cache of on-chain balances: polling screens stop paying one RPC round trip per read, and any token movement
the bank knows about clears it so a new balance shows at once."""
import pytest
from eth_account import Account

from bank import chain, rails

TOKEN = Account.create().address
HOLDER = Account.create().address


class FakeWeb3:
    """Counts balanceOf calls and returns whatever `value` currently is."""

    def __init__(self):
        self.calls = 0
        self.value = 1_500_000
        self.eth = self

    @staticmethod
    def to_checksum_address(a):
        return a

    def contract(self, address, abi):
        fake = self

        class _Call:
            def call(self):
                fake.calls += 1
                return fake.value

        class _Functions:
            def balanceOf(self, holder):
                return _Call()

        class _Contract:
            functions = _Functions()

        return _Contract()


@pytest.fixture
def fake(monkeypatch):
    w3 = FakeWeb3()
    monkeypatch.setattr(chain, "web3", lambda: w3)
    chain.forget_balances()
    yield w3
    chain.forget_balances()


def test_second_read_comes_from_the_cache(fake):
    assert chain.token_balance(TOKEN, HOLDER) == 1_500_000
    fake.value = 9_000_000
    assert chain.token_balance(TOKEN, HOLDER) == 1_500_000
    assert fake.calls == 1


def test_cache_expires(fake, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(chain.time, "monotonic", lambda: t[0])
    chain.token_balance(TOKEN, HOLDER)
    fake.value = 2_000_000
    t[0] += chain.balance_cache_seconds() + 0.1
    assert chain.token_balance(TOKEN, HOLDER) == 2_000_000
    assert fake.calls == 2


def test_forget_balances_reads_the_chain_again(fake):
    chain.token_balance(TOKEN, HOLDER)
    fake.value = 3_000_000
    chain.forget_balances()
    assert chain.token_balance(TOKEN, HOLDER) == 3_000_000


def test_cache_can_be_turned_off(fake, monkeypatch):
    monkeypatch.setenv("BANK_BALANCE_CACHE_S", "0")
    chain.token_balance(TOKEN, HOLDER)
    chain.token_balance(TOKEN, HOLDER)
    assert fake.calls == 2


def test_holders_are_cached_separately(fake):
    other = Account.create().address
    chain.token_balance(TOKEN, HOLDER)
    fake.value = 7_000_000
    assert chain.token_balance(TOKEN, other) == 7_000_000


def test_a_settled_x402_payment_clears_the_cache(fake):
    from payments import store
    chain.token_balance(TOKEN, HOLDER)
    fake.value = 500_000
    store.mark_settled("unknown-tx", "0xabc")
    assert chain.token_balance(TOKEN, HOLDER) == 500_000


def test_balances_reads_every_rail(monkeypatch):
    monkeypatch.setattr(rails, "balance", lambda rail, holder: {"usdc_base": 4.2, "dcny_base": 30.0}[rail])
    assert rails.balances(HOLDER) == {"usdc_base": 4.2, "dcny_base": 30.0}
