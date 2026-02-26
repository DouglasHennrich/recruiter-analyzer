# linkedin-docs/

Coloque aqui os perfis de candidatos exportados do **LinkedIn** como arquivos `.txt`.

## Como exportar o perfil

1. Acesse o perfil do candidato no LinkedIn (ou LinkedIn Recruiter)
2. Selecione todo o texto da página (`Cmd+A` / `Ctrl+A`)
3. Cole em um arquivo de texto e salve como `nome-candidato.txt` em UTF-8

## Convenções

- Um arquivo `.txt` por candidato
- Nomeie o arquivo com algo identificável, ex: `joao-silva.txt`
- O analisador detecta automaticamente esta pasta; basta ter ao menos um `.txt` aqui para o `linkedin_parser` entrar no fluxo

## Fluxo automático

O `analyzer.py` verifica as duas pastas ao ser executado:

| Pasta           | Parser usado       | Ativação                              |
|-----------------|--------------------|---------------------------------------|
| `pdfs/`         | `pdf_parser`       | Quando há `.pdf` ou `.docx` na pasta  |
| `linkedin-docs/`| `linkedin_parser`  | Quando há `.txt` na pasta             |

Ambas podem estar ativas ao mesmo tempo; os candidatos são mesclados antes do ranking.
