# auth.py
# Password gate shared by the main page and every page that shows team data.
# The password lives in Streamlit secrets, never in the code:
#   - locally: .streamlit/secrets.toml  (ignored by git)
#   - Streamlit Cloud: App settings › Secrets
# with the line:
#   app_password = "..."

import hmac

import streamlit as st

SECRET_KEY = "app_password"


def _expected_password() -> str | None:
    try:
        value = st.secrets[SECRET_KEY]
    except (KeyError, FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        return None
    return str(value) if value else None


def require_password(title: str = "Sistema de Análise de Corridas") -> None:
    """Show the password prompt and stop the page until the right password is entered."""
    if st.session_state.get("authenticated"):
        return

    expected = _expected_password()

    def _submit():
        typed = st.session_state.get("pwd_input", "")
        if expected and hmac.compare_digest(typed.encode(), expected.encode()):
            st.session_state["authenticated"] = True
        else:
            st.session_state["auth_error"] = True

    st.title(title)

    if expected is None:
        st.error(
            "A senha do app não está configurada. Adicione `app_password` nos Secrets do "
            "Streamlit (App settings › Secrets) ou em `.streamlit/secrets.toml` para rodar localmente."
        )
        st.stop()

    st.subheader("🔒 Digite a senha para continuar")
    st.text_input(
        "Senha",
        type="password",
        key="pwd_input",
        on_change=_submit,
        placeholder="Digite a senha e pressione Enter",
    )
    if st.session_state.get("auth_error"):
        st.error("Senha incorreta. Por favor, tente novamente.")
        st.session_state["auth_error"] = False

    st.stop()
