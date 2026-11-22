# LiviaLab

## Visão do produto

LiviaLab será um app web PWA para organização pessoal de estudos, com uma interface prática, acessível e fácil de usar. A aplicação permitirá organizar objetivos, trilhas, tarefas e anotações, acompanhar o progresso e continuar estudando sem conexão após a preparação inicial para uso offline.

A primeira versão terá somente front-end e armazenamento local. Não haverá contas, backend ou sincronização automática entre dispositivos.

## Funcionalidades e regras

### Objetivos, trilhas e tarefas

- **Objetivos:** resultados de aprendizado, com título e descrição.
- **Trilhas:** sequências ordenadas de tarefas, vinculadas opcionalmente a um objetivo. Um objetivo pode conter várias trilhas.
- **Tarefas:** ações concretas, avulsas ou vinculadas a uma única trilha, com título, descrição e prazo opcional.
- A aplicação permitirá criar, visualizar, editar e excluir objetivos, trilhas e tarefas.
- Todos os registros terão identificador, data de criação e data de atualização.

### Status e progresso

- Tarefas terão status manual: não iniciada, em progresso ou concluída.
- Trilhas calcularão seu progresso pela proporção de tarefas concluídas.
- Objetivos calcularão seu progresso pelas tarefas das trilhas vinculadas, sem contar cada trilha com o mesmo peso.
- Para objetivos e trilhas com tarefas, o status será calculado:
  - Concluído quando todas as tarefas estiverem concluídas.
  - Não iniciado quando todas as tarefas estiverem não iniciadas.
  - Em progresso nos demais casos.
- Objetivos e trilhas sem tarefas terão status manual e não exibirão percentual.
- Atraso será um indicador separado, aplicado a tarefas não concluídas cujo prazo já passou.

### Notas

- Uma seção própria permitirá criar, visualizar, editar e excluir documentos independentes.
- Cada nota terá título, conteúdo formatado e possibilidade de grifar trechos.
- Será possível buscar notas por título e conteúdo.
- As notas terão salvamento automático com indicação de sucesso ou falha.

### Exclusão

- Excluir um objetivo preservará suas trilhas, removendo o vínculo.
- Excluir uma trilha preservará suas tarefas como avulsas.
- Exclusões exigirão confirmação clara.

### Exportação em PDF

- Será possível exportar objetivos, trilhas, tarefas e notas, individualmente ou por seção.
- Os PDFs terão layout próprio para leitura e impressão, preservando acentos, grifos, hierarquia e quebras de página legíveis.
- A exportação em PDF será voltada à leitura e ao compartilhamento; ela não substituirá o backup restaurável.

## Interface e experiência

### Identidade visual

- Tema claro com fundo `#F2F2F2`.
- Texto principal em `#0D0D0D`.
- Destaques em `#73030D` e `#732F3B`.
- Detalhes neutros em `#8C8C8C`, respeitando o contraste necessário para cada uso.
- Tipografia, espaçamento e hierarquia visual consistentes, com componentes adaptados à identidade do LiviaLab.
- Interface responsiva, priorizando o uso no celular.

### Navegação

- Cabeçalho simples com saudação, nome configurável e data local. Exemplo: “Bom dia, Livia! Hoje é 17/11/2026. Organize seus estudos.”
- Menu inferior com cinco destinos: Início, Tarefas, Trilhas, Objetivos e Notas.
- Configurações em acesso secundário, incluindo nome, backup e restauração.
- Ações frequentes acessíveis em até três interações, sem impor esse limite a fluxos complexos.

### Telas e interações

- A Home mostrará tarefas de hoje, atrasadas, acesso para continuar estudos em andamento e resumos de progresso.
- As listagens terão busca e filtros por status; tarefas também poderão ser filtradas por prazo.
- A seção de Notas terá um botão de criação no canto inferior direito, sem sobrepor conteúdo ou navegação.
- Estados vazios apresentarão orientação para começar.
- Erros terão mensagens claras e acionáveis.
- A interface permitirá navegação por teclado, exibirá foco visível e identificará status além do uso de cores.

## Tecnologia e arquitetura

- **React + TypeScript + Vite:** interface e ferramentas de desenvolvimento.
- **IndexedDB + Dexie.js:** persistência local e migrações do banco.
- **shadcn/ui:** base de componentes adaptados à identidade visual.
- **API nativa `crypto.randomUUID()`:** geração de identificadores.
- **vite-plugin-pwa:** integração do manifesto e do service worker ao Vite.
- Organizar o código por funcionalidades, como objetivos, trilhas, tarefas e notas.
- Reservar a pasta `public` para arquivos estáticos; ela não definirá as rotas da aplicação.
- Definir as rotas no código e configurar a hospedagem para permitir abertura e atualização de URLs internas.

## Acesso e privacidade

- A aplicação terá um UUID fixo no endereço de entrada, por exemplo: `https://www.livialab.com/360cc0cc-0777-48bb-a0a9-7ef11aa9e0a7`.
- A raiz do domínio e os caminhos inválidos exibirão uma tela de “Página não encontrada”.
- O UUID e essa tela oferecerão discrição, sem autenticação ou garantia de acesso privado.
- UUIDs nos caminhos não serão tratados como isolamento dos dados locais.
- Cada navegador manterá seus próprios registros; compartilhar o link não compartilhará os estudos.
- Controle real de acesso exigirá uma revisão específica da arquitetura, com autenticação ou proteção na hospedagem.

## PWA e funcionamento offline

- A aplicação será hospedada com HTTPS e terá manifesto, ícones e service worker.
- Será possível instalar o app nos dispositivos e navegadores compatíveis.
- Após o primeiro carregamento e a preparação do cache, será possível abrir, consultar, criar e editar registros sem internet.
- A interface mostrará quando o app estiver pronto para uso offline.
- Novas versões serão anunciadas, e as atualizações serão aplicadas somente após salvar edições pendentes.

## Persistência, backup e restauração

- O banco será versionado com migrações que preservem os registros existentes.
- A aplicação solicitará armazenamento persistente quando disponível e tratará falhas de gravação.
- Será possível exportar um backup completo em JSON versionado, incluindo registros, vínculos e configurações.
- O arquivo de backup será validado antes da importação.
- Na primeira versão, a restauração substituirá os dados locais mediante confirmação e ocorrerá em transação.
- Arquivos inválidos serão rejeitados sem alterar os dados existentes.
- A interface explicará que limpar os dados do navegador pode apagar os estudos e recomendará manter backups.
- A transferência entre dispositivos será manual, por exportação e restauração de backup.

## Critérios de aceite

Antes de considerar o MVP concluído, verificar:

- Criar registros, fechar e reabrir o app sem perder os dados.
- Consultar, criar, editar e excluir registros offline após a preparação do cache.
- Calcular corretamente o progresso e os status de objetivos e trilhas.
- Preservar trilhas e tarefas conforme as regras de exclusão de vínculos.
- Salvar notas automaticamente e informar falhas sem apresentar um falso estado de sucesso.
- Exportar e restaurar um backup preservando registros, vínculos e configurações.
- Rejeitar backups inválidos sem modificar os dados locais.
- Atualizar a aplicação e migrar o banco preservando registros e edições pendentes.
- Gerar PDFs legíveis com textos longos, acentos, grifos e quebras de página.
- Abrir e atualizar URLs internas diretamente na hospedagem.
- Instalar e abrir o PWA nos dispositivos compatíveis.
- Usar os principais fluxos no celular e por teclado.

## Escopo da primeira versão

O MVP incluirá CRUD de objetivos, trilhas, tarefas e notas; vínculos entre os estudos; progresso; notas formatadas com grifo; funcionamento offline; backup restaurável; e exportação em PDF.

Pomodoro, recorrência, notificações, colaboração, contas e sincronização automática ficarão para versões futuras.
