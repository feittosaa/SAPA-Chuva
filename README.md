<p align="center">
  <img src="web/logo.png" width="140" alt="Logo do SAPA-Chuva">
</p>

# SAPA-Chuva

**Medir. Interpretar. Alertar.**

> 🎓 **Trabalho acadêmico.** Este projeto foi desenvolvido para a disciplina de **TCD**
> da faculdade. É um protótipo de estudo, **não** um sistema real de alerta de enchentes
> e não deve ser usado para decisões de segurança.

O SAPA-Chuva monitora a chuva e o nível de um rio com sensores ligados a um Arduino e
avisa as pessoas cadastradas por mensagem no Telegram.

## Como funciona

```
Sensores  ──►  Arduino  ──USB/serial──►  servidor.py  ──►  Bot do Telegram  ──►  celular
(chuva + boia)                               │
                                             └──►  página web (status + cadastro por QR code)
```

1. **Medir:** um sensor de chuva (saída analógica `A0` e digital `D2`) e uma boia de nível
   ligados ao Arduino.
2. **Interpretar:** o Arduino classifica a situação em `SEGURO`, `AVISO`, `ATENCAO`,
   `PERIGO` ou `TRANSBORDAMENTO` e envia uma linha de texto pela porta serial. O servidor só confirma uma
   mudança depois de algumas leituras iguais seguidas, para evitar alarme falso.
3. **Alertar:** o servidor manda a mensagem pelo Telegram para quem se cadastrou.

### Regras dos avisos

| Situação | Mensagem? |
|---|---|
| Sem chuva, nada mudou | Não |
| Começou a chover, piorou, melhorou ou a chuva parou | Sim |
| Chuva continua no mesmo estado | Lembrete a cada 60 min |

Entre duas mudanças de estado há um intervalo mínimo de 10 min, para o bot não encher
o celular de mensagens. Os estados `PERIGO` e `TRANSBORDAMENTO` ignoram esse intervalo. Os valores podem ser
alterados no `config.json`.

### Cadastro

A página mostra um **QR code** do bot. A pessoa aponta a câmera do celular, abre o bot no
Telegram e toca em **Iniciar**. O servidor registra o cadastro automaticamente.
(O Telegram não permite que um bot envie mensagem a um número de telefone; o bot só fala
com quem iniciou a conversa.)

## Como executar

Requisitos: Python 3, um bot criado no [@BotFather](https://t.me/BotFather) e, para uso
real, o Arduino conectado por USB.

```bash
git clone https://github.com/feittosaa/SAPA-Chuva.git
cd SAPA-Chuva
bash iniciar.sh                # com o Arduino
bash iniciar.sh --simulado     # sem o Arduino, para demonstração
```

O `iniciar.sh` cria o ambiente virtual, instala as dependências, cria o `config.json`
na primeira vez e abre o navegador em `http://localhost:8000`.
No Windows, use `iniciar.bat` (ou `iniciar_simulado.bat`).

### Configuração

Copie `config.example.json` para `config.json` e preencha o campo `token` com o token do
seu bot. **Esse arquivo contém uma senha e não é versionado** (está no `.gitignore`).

| Campo | Padrão | Descrição |
|---|---|---|
| `token` | — | Token do bot, fornecido pelo BotFather |
| `porta` | `"auto"` | Porta serial (`/dev/ttyUSB0`, `COM3`...) ou detecção automática |
| `baud` | `9600` | Velocidade da serial |
| `cooldown_min` | `10` | Intervalo mínimo entre avisos de mudança de estado |
| `repetir_min` | `60` | Lembrete enquanto a chuva continua no mesmo estado |
| `leituras_para_confirmar` | `3` | Leituras iguais seguidas para confirmar uma mudança |
| `perigo_ignora_timer` | `true` | `PERIGO` é enviado mesmo dentro do intervalo mínimo |
| `porta_web` | `8000` | Porta da página |
| `boia_vazio` | `312` | Valor bruto da boia quando está vazia (`null` desliga a calibração) |
| `boia_cheio` | `26` | Valor bruto da boia quando está cheia |

No Linux, o usuário precisa estar no grupo `dialout` para ler a porta serial
(`sudo usermod -aG dialout $USER`).

## Formato esperado do Arduino

O servidor lê linhas na serial (9600 baud) neste formato. O estado entre colchetes e o
percentual entre parênteses são o que importa:

```
[ SEGURO ] Rio normal, sem chuva | Chuva: NAO (A0: 1020 | D2: 1) | Boia: 310 (25%)
[ AVISO ] Comecou a chover, nivel baixo | Chuva: SIM (A0: 1021 | D2: 0) | Boia: 310 (25%)
```

Se o Arduino enviar um estado que o servidor não conhece, a página mostra um aviso com o nome
dele (e nenhum alerta é disparado), em vez de continuar exibindo um estado antigo.

O código (`.ino`) do Arduino **não faz parte deste repositório**.

## Estrutura

```
servidor.py          backend: leitura serial, bot do Telegram, regras de aviso e servidor web
web/                 página (HTML + JavaScript) e logo
iniciar.sh / .bat    instalam o que falta e executam o projeto
config.example.json  modelo de configuração
requirements.txt     dependências (pyserial, qrcode)
```

## Contexto

Trabalho prático da disciplina de **TCD**, feito em ambiente universitário como projeto
de estudo.
