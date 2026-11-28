# AION 2 PvP Overlay (para Quest Log)

Overlay leve para o PvP do **AION 2** que mostra, por cima do jogo:

- **Kills / Deaths / Assists** da sessão
- **Quem te matou** e **quem você matou** por último (classe, CP e diferença para o seu CP)
- **Inimigos por perto**, ordenados por CP
- Clique em um jogador para ver detalhes (GS, nível, legião, grau do Abismo)
- Histórico salvo em CSV, fundo com opacidade ajustável, efeitos visuais

O overlay **não mexe no jogo**: ele apenas lê os arquivos de log que o
[Quest Log](https://questlog.gg) já salva no seu PC.

## Download

**[⬇ Baixar a última versão (.exe)](https://github.com/gustavosarti/AION2-OVERLAY-FOR-QUESTLOG/releases/latest/download/AionPvPOverlay.exe)**

Página de download: https://gustavosarti.github.io/AION2-OVERLAY-FOR-QUESTLOG/

## Como usar

1. Instale e abra o **Quest Log** (ele grava os logs que o overlay lê).
2. Jogue em **janela sem bordas** (em tela cheia exclusiva o overlay fica atrás do jogo).
3. Abra o `AionPvPOverlay.exe`.
   - Se o Windows avisar "aplicativo não reconhecido": **Mais informações → Executar assim mesmo**.

Configurações (⚙): opacidade do fundo, número de linhas, diferença de CP, legião,
travar posição e "Histórico da sessão PvP". Ficam salvas em `%APPDATA%\AionPvPOverlay`.

### Ícones das classes

Para usar outros ícones, coloque PNGs com os nomes
`gladiator`, `templar`, `assassin`, `ranger`, `sorcerer`, `elementalist`, `cleric`, `chanter`
em **`%APPDATA%\AionPvPOverlay\icons`** (vale para qualquer .exe, em qualquer pasta)
ou numa pasta `icons` ao lado do programa.

## Rodar pelo código

Requer Python 3 (python.org) com Pillow:

```bat
pip install pillow
python pvp_overlay.py
```

Ou use `Abrir PvP Overlay.bat`. Para gerar o .exe localmente: `Gerar EXE.bat`.

## Nova versão

Rode `Publicar no GitHub.bat` e digite o número da versão (ex.: `1.1.1`). Ele atualiza
`APP_VERSION`, envia o código e cria a tag `v1.1.1`. O GitHub Actions gera o `.exe` e
publica a release sozinho; a página de download e o botão **⬆ atualizar** do app passam
a oferecer a nova versão.

---

Projeto de fã, sem vínculo com NCSOFT ou Quest Log. Use por sua conta e risco.
