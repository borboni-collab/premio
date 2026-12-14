# Prêmio · CALL e PUT

App pessoal para vender CALL coberta e PUT garantida. Os dados de fechamento da B3
(ações e opções) são atualizados sozinhos todo dia útil à noite. Suas operações ficam
só no aparelho (localStorage). Sem servidor, sem custo.

## Publicar (uns 5 minutos)
1. No GitHub: **New repository** (público, nome livre, ex.: `premio`).
2. **Add file → Upload files** e envie TODO o conteúdo desta pasta (inclusive `.github`, `scripts`, `data`). Se o GitHub não aceitar a pasta oculta `.github`, use o terminal:
   `git remote add origin https://github.com/SEU_USUARIO/premio.git && git push -u origin main`
3. **Settings → Pages**: Source = *Deploy from a branch*, branch `main`, pasta `/ (root)`.
4. **Settings → Actions → General → Workflow permissions**: *Read and write permissions*.
5. Aba **Actions → Atualizar dados da B3 → Run workflow** (gera `data/market.json` pela primeira vez).
6. Abra `https://SEU_USUARIO.github.io/premio/` e use *Compartilhar → Adicionar à Tela de Início*.

## Observações
- Dados de fechamento do pregão anterior (arquivo público COTAHIST da B3), não em tempo real.
- Se o robô falhar, o log da aba Actions mostra o motivo (a B3 pode mudar a URL em `scripts/fetch_b3.py`).
- Limpar os dados do navegador apaga suas operações: use *Ajustes → Backup*.
- Ferramenta de organização, não é recomendação de investimento.
