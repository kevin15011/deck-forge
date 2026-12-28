# Definición de producto: Complemento Multiwork en Blood para Deck

> Especificación de producto y requisitos técnicos mínimos para construir una herramienta independiente en Blood que habilite trabajo paralelo con Git worktrees, auto-work en issues etiquetados para Deck y entrega de PRs listos para revisión humana exclusivamente para Deck.

## Contenido

1. [Visión y filosofía de trabajo](#visión-y-filosofía-de-trabajo)
2. [Alcance: dentro y fuera del MVP](#alcance-dentro-y-fuera-del-mvp)
3. [Modo 1: Multiwork, Git y plantillas](#modo-1-multiwork-git-y-plantillas)
4. [Modo 2: Auto-work, PRs y seguimiento](#modo-2-auto-work-prs-y-seguimiento)
5. [Coordinación con IA y gestión de recursos](#coordinación-con-ia-y-gestión-de-recursos)
6. [Requisitos técnicos reales en Deck](#requisitos-técnicos-reales-en-deck)
7. [Flujo en desarrollo y producción](#flujo-en-desarrollo-y-producción)
8. [Qué debemos tener al final (criterios de éxito)](#qué-debemos-tener-al-final-criterios-de-éxito)

---

## Visión y filosofía de trabajo

- **Naturaleza:** Proyecto independiente en Blood (repo separado de Deck)
- **Destino:** Exclusivo para el ecosistema de Deck (sin runners externos)
- **Estado en Deck:** Instalable opcionalmente con etiqueta `(Experimental)`
- **Ejecución:** 100% local en la PC del usuario (sin servidor en la nube)
- **Entrega final:** PR abierto, con CI y revisiones automáticas resueltas, listo para revisión humana (sin auto-merge)

Esta herramienta define una forma de trabajar con Deck basada en paralelismo seguro: cada tarea o issue corre en su propio `git worktree` aislado y en su propia sesión visible de Deck, avanzando hasta abrir su Pull Request y resolver todo lo que no requiera al usuario. La meta es multiplicar tu volumen mensual de PRs llegando a revisar entregas ya listas para aprobar y fusionar.

Se construye en un repositorio independiente en Blood para experimentar con el lenguaje sin comprometer la estabilidad del núcleo de Deck en Rust. Si el usuario no la instala o la desactiva, Deck sigue operando sin cambios.

---

## Alcance: dentro y fuera del MVP

| Dimensión | Incluido en v0.1 | Fuera de v0.1 |
| --- | --- | --- |
| **Runners** | Solo Deck usando un perfil de modelos de Deck por proyecto | Claude Code, Codex, Antigravity u OpenCode como runners independientes |
| **Trabajo paralelo** | Worktrees aislados, reglas Git/plantillas y gestión de recursos de la PC | Orquestación remota o distribuida entre varias máquinas |
| **Issues y PRs** | Revisión programada y manual sin duplicados, entrega en PR y seguimiento de CI / revisores externos (como CodeOtter) | Auto-merge de PRs (la aprobación y fusión siempre son humanas) |
| **Coordinación IA** | Apoyo de un modelo reutilizando una conexión ya configurada en Deck para triage, instrucciones y seguimiento | Gestión independiente de API keys o proveedores fuera de Deck |
| **Integración UI** | Instalación y activación en `Settings → Agents & tools` como `(Experimental)` | Interfaz gráfica independiente fuera de Deck |
| **Plataformas** | Linux x86-64 y macOS Apple Silicon (alineado con Deck y Blood) | Soporte nativo para Windows |

---

## Modo 1: Multiwork, Git y plantillas

El núcleo gestiona el ciclo de vida completo de cada worktree, las convenciones de Git del proyecto y las reglas de seguridad para que varios agentes trabajen en paralelo sin pisarse.

### Gestión de worktrees y guardrails

- **Creación predecible:** crea rama y linked worktree estándar en una ruta consistente por proyecto, sin ensuciar el checkout principal.
- **Preparación del entorno:** permite copiar archivos locales ignorados necesarios para trabajar (como `.env`) según configuración por proyecto.
- **Visibilidad del estado:** lista worktrees activos con rama, estado limpio o con cambios, commits adelante o atrás respecto a la rama destino, sesión de Deck y PR asociado.
- **Detección temprana de choques:** avisa si dos worktrees activos están modificando los mismos archivos antes de llegar al merge.
- **Guardrails obligatorios:** prohíbe trabajar directo sobre la rama destino protegida y nunca borra un worktree con cambios sin commit ni ramas sin mergear salvo confirmación explícita.
- **Limpieza segura:** elimina worktrees de PRs ya fusionados o cerrados y poda referencias huérfanas de Git.

### Rama destino, convenciones de Git y plantillas

- **Rama destino de PR:** Configurable por proyecto (por ejemplo `main`, `develop` o `staging`)
- **Prioridad 1:** Reglas e instrucciones definidas dentro del propio repositorio (`AGENTS.md`, `CONTRIBUTING.md`, plantillas `.github/`)
- **Prioridad 2:** Convención y plantillas configuradas explícitamente en la herramienta para ese proyecto
- **Por defecto:** Conventional Commits en inglés (`feat:`, `fix:`, `chore:`, etc.) si el repo ni el proyecto definen otra regla

Cada proyecto permite configurar plantillas para mensajes de commit, nombres de rama y título/cuerpo de los PRs. Si el repositorio ya tiene sus propias convenciones o plantillas (como `.github/pull_request_template.md`), esas siempre tienen prioridad sobre los ajustes genéricos.

---

## Modo 2: Auto-work, PRs y seguimiento

Opcional y desactivado por defecto en cada proyecto. Permite trabajar automáticamente en issues etiquetados para Deck —tanto en revisiones programadas como bajo disparo manual— llevando cada uno hasta un PR revisado y listo para ti.

### Configuración y disparo (programado o manual)

- **Activación:** Interruptor independiente por proyecto (apagado por defecto)
- **Perfil de modelos:** Un único perfil de modelos de Deck activo por proyecto
- **Revisión programada:** Intervalo configurable local (por ejemplo cada 15, 30 o 60 min)
- **Revisión manual:** Disparo bajo demanda en cualquier momento sin pisar issues en curso, ya revisados o con PR abierto/finalizado

Solo se permite un perfil de modelos de Deck por proyecto para evitar que dos configuraciones se pisen. El disparo manual reutiliza exactamente el mismo registro de estado que la revisión programada, garantizando idempotencia total.

### Etiqueta de gestión de Deck (sin estados en GitHub)

En lugar de mantener múltiples estados en los issues de GitHub, el proyecto usa una única etiqueta configurable que indica cuáles issues gestiona Deck. Si quieres trabajar un issue por tu cuenta, simplemente no le pones la etiqueta o se la quitas.

- **Etiqueta única de gestión:** el issue lleva la etiqueta configurada para el proyecto (por ejemplo `deck`), señalando explícitamente que queda bajo gestión automática de Deck.
- **Etiquetador permitido:** la etiqueta debe haber sido aplicada por el dueño del repositorio o un usuario en la lista permitida (evitando ejecuciones por terceros o spam).
- **Control local sin duplicados:** el issue está abierto y no tiene ya un worktree activo, una sesión en curso, un estado ya procesado ni un PR abierto o finalizado asociado.

### Ciclo completo hasta PR listo (sin auto-merge)

1. **Detección local-first:** Si la PC está apagada o Deck cerrado, no corre nada. Al encenderse (o al disparar una revisión manual), detecta solo issues pendientes con la etiqueta de gestión de Deck.
2. **Worktree aislado y sesión visible de Deck:** Por cada issue elegible dentro de la capacidad disponible de la PC, crea un worktree y abre una sesión visible en Deck con el contexto, convenciones Git y plantilla del proyecto.
3. **Apertura obligatoria del PR (solo solicitado):** Cada tarea o issue termina abriendo su PR hacia la rama destino configurada para disparar CI y apps de revisión del repo. Nunca se fusiona automáticamente.
4. **Seguimiento de CI y revisores externos:** Mientras el PR tenga checks de CI o revisiones externas pendientes (como CodeOtter u otros bots), la herramienta hace seguimiento hasta que terminen.
5. **Auto-intervención antes de molestarte:** Si falla el CI o el revisor externo señala correcciones accionables que no requieren decisión tuya, re-interviene el PR en su sesión/worktree, corrige y vuelve a validar hasta dejarlo listo para tu revisión final.

---

## Coordinación con IA y gestión de recursos

### Apoyo de IA reutilizando conexiones de Deck

La herramienta se apoya en un modelo de IA reutilizando una conexión ya configurada en Deck (sin duplicar API keys ni cuentas) para las decisiones de análisis, organización y coordinación:

- **Revisión y preparación de issues:** interpreta cada issue etiquetado para Deck y arma instrucciones claras y contextualizadas para la sesión.
- **Organización y sincronización:** detecta posibles dependencias o solapamientos entre tareas paralelas y decide el orden de la cola.
- **Evaluación de feedback en PRs:** analiza fallos de CI y comentarios de revisores externos (como CodeOtter) para distinguir qué puede corregirse automáticamente y qué requiere decisión del usuario.
- **Comunicación con Deck:** mantiene coherentes los mensajes, estados y reintentos entre la herramienta y cada sesión visible.

### Gestión de recursos de la PC

Como proyectos distintos tienen exigencias muy diferentes al compilar o correr tests en paralelo, la herramienta protege activamente el rendimiento de tu equipo:

- **Límites de concurrencia configurables:** tope global de sesiones paralelas en la PC y tope específico por proyecto (por ejemplo 1 o 2 en proyectos pesados de compilación).
- **Umbrales de salud del equipo:** verifica carga de CPU, memoria RAM y espacio libre en disco antes de lanzar nuevos worktrees o sesiones.
- **Cola de espera ordenada:** si hay más issues etiquetados para Deck que capacidad disponible, los deja en cola local y los arranca automáticamente a medida que se liberan recursos.

---

## Requisitos técnicos reales en Deck

> **Hallazgos clave verificados en `kevin15011/deck`:** Deck ya entiende linked worktrees estándar en su panel de revisión Git, pero necesita cuatro piezas mínimas para soportar este complemento: apertura externa de sesiones visibles, perfiles persistidos en el host, reutilización de una conexión de modelo para el coordinador y el alta en Settings como herramienta `(Experimental)`.

| Área en Deck | Estado actual verificado | Necesario para este producto |
| --- | --- | --- |
| **Sesiones visibles** | Solo se crean desde la UI vía `POST /api/sessions` (exige cookie y `Origin`); no existe CLI ni API externa. | Punto de entrada local autenticado (reutilizando `<state>/launcher.json` o CLI local) para crear y retomar sesiones visibles con proyecto, ruta del worktree, título, instrucciones y perfil. |
| **Perfiles de modelos** | Viven solo en `localStorage` del navegador (`deck2.session.assignment-profiles`); el host guarda defaults globales y configs por proyecto en `state.db`. | Persistir o sincronizar los perfiles de asignación en el host (`state.db`) para usarlos desde el auto-work sin depender de una pestaña abierta. |
| **Conexión IA reutilizable** | Deck administra internamente sus runners y modelos (`GET /api/models`), sin exponer un canal local para complementos. | Permitir que el complemento invoque un modelo configurado en Deck para sus tareas de análisis, triage y seguimiento de PRs sin duplicar credenciales. |
| **Instalación en UI** | Herramientas externas fijas en `Settings → Agents & tools` (`external_tools.rs`, `meta['external_tools_v1']`), sin etiqueta `(Experimental)`. | Agregar el complemento a la lista de herramientas externas con marca visual `(Experimental)`, controles de instalar/activar y botón de revisión manual. |
| **Git worktrees** | `ConfinedGit::prepare` en `git_review.rs` ya resuelve linked worktrees estándar y `git worktree list` está permitido en solo lectura. | Mantener linked worktrees estándar de Git y permitir que cada sesión apunte su directorio de trabajo al worktree creado. |
| **Binarios y releases** | Deck compila y publica `linux-x64` y `darwin-arm64` en `~/.local/bin/deck` con herramientas gestionadas en `~/.local/share/deck2-managed-v1`. | Publicar binarios del complemento en Blood para las mismas plataformas (`linux-x64` y `darwin-arm64`). |

---

## Flujo en desarrollo y producción

Como el complemento vive en su propio repositorio en Blood y evoluciona en paralelo con Deck, ambos modos deben convivir sin mezclar datos ni romper tu instalación diaria de Deck.

| Aspecto | Producción | Desarrollo (Blood + Deck en paralelo) |
| --- | --- | --- |
| **Origen del binario** | Descargado desde releases del repo independiente a `~/.local/share/deck2-managed-v1` desde `Settings → Agents & tools`. | Sobrescrito mediante variable de entorno (por ejemplo `DECK_MULTIWORK_BIN`) apuntando al binario local recién compilado en Blood. |
| **Estado de Deck** | Directorio por defecto `${XDG_STATE_HOME:-~/.local/state}/deck2`. | Directorio aislado pasando `--state-dir` al arrancar Deck en dev para no tocar sesiones ni config reales. |
| **Compatibilidad** | Deck valida una versión mínima de contrato (`--version` o handshake simple) al iniciar la herramienta. | Mismo chequeo de versión de contrato para detectar de inmediato si el repo de Blood y la rama dev de Deck se desincronizaron. |
| **Pruebas seguras** | Repos reales del usuario con etiqueta única de gestión de Deck y límites de recursos. | Repositorio sandbox dedicado con issues de prueba, checks simulados y modo `--dry-run` para validar todo el ciclo sin tocar repos reales. |

---

## Qué debemos tener al final (criterios de éxito)

El MVP se considera completo cuando se cumplen todos estos puntos de punta a punta:

- El complemento vive en su propio repositorio en Blood y compila un binario nativo funcional para `linux-x64` y `darwin-arm64`.
- En Deck aparece en `Settings → Agents & tools` con la etiqueta `(Experimental)` y puede instalarse, activarse y desactivarse sin afectar el resto de Deck.
- Cada tarea o issue corre en su propio worktree y sesión visible de Deck respetando la rama destino, las convenciones del repo (o Conventional Commits en inglés por defecto) y las plantillas configuradas, y termina con su PR abierto (sin fusionar).
- Puedes activar auto-work por proyecto con un único perfil de modelos de Deck, ejecutar revisiones programadas o manuales sin duplicar issues en curso o finalizados, y respetar límites de concurrencia y recursos de la PC.
- El coordinador apoyado en IA (reutilizando una conexión de Deck) hace seguimiento a los PRs abiertos ante checks de CI y revisores externos (como CodeOtter) y re-interviene automáticamente todo lo corregible antes de tu revisión.
- Si la PC está apagada, nada corre y al encenderse el flujo retoma limpiamente en el siguiente ciclo.
- Puedes compilar cambios locales en el repo de Blood y probarlos inmediatamente contra Deck en desarrollo usando `--state-dir` aislado y override de binario, sin afectar tu Deck de producción.
