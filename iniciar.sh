#!/usr/bin/env bash
# Instala o que falta e roda o monitor de enchente.
#   bash iniciar.sh              com o Arduino conectado
#   bash iniciar.sh --simulado   sem o Arduino (plano B da demonstração)
cd "$(dirname "$0")" || exit 1

# ---------- 1) Python ----------
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 não encontrado. Instale com: sudo apt install python3 python3-venv"
  exit 1
fi

# ---------- 2) ambiente virtual + dependências ----------
# Pendrives (exFAT/FAT/NTFS) não aceitam links simbólicos, que o venv precisa.
# Nesse caso o ambiente fica em ~/.cache e só o código fica no pendrive.
VENV=".venv"
if ln -s alvo .teste_link 2>/dev/null; then
  rm -f .teste_link
else
  VENV="$HOME/.cache/sapa-chuva/venv"
  mkdir -p "$(dirname "$VENV")"
fi
PY="$VENV/bin/python"

if [ ! -x "$PY" ]; then
  echo "Criando ambiente virtual em $VENV ..."
  if ! python3 -m venv "$VENV"; then
    rm -rf "$VENV"
    echo "Falta o módulo venv. Instale com: sudo apt install python3-venv"
    exit 1
  fi
fi
echo "Verificando dependências..."
# 1º tenta os pacotes que vão junto no pendrive (pasta wheels, funciona sem internet);
# se não der, baixa da internet.
"$PY" -m pip install -q --disable-pip-version-check --no-index --find-links wheels -r requirements.txt 2>/dev/null \
  || "$PY" -m pip install -q --disable-pip-version-check -r requirements.txt \
  || { echo "Falha ao instalar as dependências (sem internet e sem a pasta wheels?)."; exit 1; }

# ---------- 3) configuração (token do bot) ----------
if [ ! -f config.json ]; then
  cp config.example.json config.json
  echo
  echo "Primeira execução: vai abrir o config.json."
  echo "Troque COLE_O_TOKEN_DO_BOTFATHER_AQUI pelo token do bot, salve e saia."
  read -rp "Pressione Enter para abrir... " _
  "${EDITOR:-nano}" config.json
fi
if grep -q "COLE_O_TOKEN" config.json; then
  echo
  echo "AVISO: o token ainda não foi preenchido em config.json."
  echo "O painel abre, mas nenhuma mensagem será enviada ao Telegram."
  echo
fi

# ---------- 4) permissão da porta serial (só importa com o Arduino) ----------
if [[ " $* " != *" --simulado "* ]]; then
  if ! compgen -G "/dev/ttyUSB*" >/dev/null && ! compgen -G "/dev/ttyACM*" >/dev/null; then
    echo "AVISO: nenhuma porta /dev/ttyUSB* ou /dev/ttyACM* encontrada."
    echo "  Confira o cabo USB. Se o Arduino é um clone (CH340) e a porta não aparece,"
    echo "  o serviço brltty pode estar atrapalhando: sudo apt remove brltty"
    echo
  elif ! id -nG | tr ' ' '\n' | grep -qx dialout; then
    echo "AVISO: seu usuário não está no grupo 'dialout' e não vai conseguir ler a porta."
    echo "  Rode: sudo usermod -aG dialout \$USER   e depois saia da sessão e entre de novo."
    echo
  fi
fi

# ---------- 5) abre o navegador e roda ----------
( sleep 3; xdg-open http://localhost:8000 >/dev/null 2>&1 ) &
exec "$PY" servidor.py "$@"
