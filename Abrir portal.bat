@echo off
rem Abre o Portal das Lojas (dados reais importados do app interno) com o Python do projeto (.venv), na porta 8502, so para esta maquina (localhost), nao para a rede.
rem De dois cliques neste arquivo. Para fechar o portal, feche esta janela. Como entrar: README.md desta pasta.
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo Nao encontrei o ambiente .venv na pasta do projeto. Veja a secao 1 do README.md do projeto.
    pause
    exit /b 1
)
rem Porta 8502 ocupada quer dizer que o portal ja esta aberto em outra janela preta. Em vez do erro do
rem Streamlit ("Port 8502 is not available"), avisa e abre o navegador no portal que esta rodando.
rem Quem escuta na porta aparece no netstat com o endereco remoto 0.0.0.0:0 (ou [::]:0), em qualquer idioma
rem do Windows. O netstat responde em 0,1 s; o PowerShell usado antes levava 1,5 s.
netstat -ano | findstr /R /C:":8502  *0\.0\.0\.0:0 " /C:":8502  *\[::\]:0 " >nul
if not errorlevel 1 (
    echo O portal ja esta aberto em outra janela preta, na porta 8502. Abrindo o navegador nele.
    echo.
    echo Se o portal mudou depois que aquela janela foi aberta, feche aquela janela e de dois cliques
    echo neste arquivo de novo: assim abre a versao mais nova.
    start "" "http://localhost:8502"
    echo.
    pause
    exit /b 0
)
".venv\Scripts\python.exe" -m streamlit run portal_lojas\app.py --server.address localhost --server.port 8502
pause
