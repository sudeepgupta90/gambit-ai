# Diagram sources

The Mermaid source of every diagram in [architecture.md](../architecture.md) and
[architecture-details.md](../architecture-details.md). The heading of each one is the name of its picture in this
folder. After a change here, make the picture again, for example by pasting the source into
[mermaid.live](https://mermaid.live) and saving it as a PNG.

## architecture-overview

```mermaid
flowchart LR
    player(["You"])
    subgraph sites["Chess sites, only read from"]
        chesscom["Chess.com"]
        lichess["Lichess"]
    end
    subgraph computer["Your computer"]
        gambit["<b>gambit</b><br/>command line"]
        stockfish["<b>Stockfish</b><br/>chess engine"]
        db[("<b>data/gambit.db</b><br/>games and evaluations")]
        files["<b>Markdown files</b><br/>report, plan and progress,<br/>for you to read"]
    end
    chatbot["A chatbot,<br/>if you want one"]

    player -- "runs a command" --> gambit
    sites -- "your public games" --> gambit
    gambit <-- "positions and evaluations" --> stockfish
    gambit <-- "keeps what is done" --> db
    gambit -- "writes" --> files
    gambit -. "facts about a move:<br/>you paste them, or it asks" .-> chatbot
```

## architecture-data-flow

```mermaid
flowchart TB
    api["Chess.com or Lichess<br/><i>JSON records</i>"]
    game["<b>Game</b><br/>moves with clocks, ratings, result"]
    evals["<b>PositionEval</b>, one for each position<br/>score, best line, mate, second-best score"]
    facts["<b>GameFacts</b> with a <b>MoveFact</b> for each move<br/>win chance lost, cause, tactic, phase, time, opening"]
    findings["<b>Findings</b> across many games<br/>patterns, themes, opening moves to change, style"]
    markdown["<b>Markdown</b><br/>report, plan or progress"]
    one["<b>One game or one move</b><br/>gambit game"]
    db[("data/gambit.db")]

    api -- "download, keep the player's view" --> game
    game -- "Stockfish, the slow step" --> evals
    evals -- "replay the game, compare each move with the best" --> facts
    facts -- "count what repeats, compare with the opponents" --> findings
    findings -- "choose what matters, put it into words" --> markdown
    facts --> one
    game -. "stored" .-> db
    evals -. "stored" .-> db
```

## architecture-commands

```mermaid
flowchart LR
    subgraph shared["Used by every command"]
        config["<b>config.toml</b><br/>your settings"]
        db[("<b>gambit.db</b><br/>games and evaluations")]
    end
    subgraph commands["Commands"]
        report["gambit report"]
        plan["gambit plan"]
        progress["gambit progress"]
        game["gambit game"]
        coach["gambit coach"]
    end
    reports["data/reports/*.md"]
    week["<b>data/plans/*.json</b><br/>this week and earlier focuses"]
    plans["data/plans/*.md"]
    progresses["data/progress/*.md"]
    screen["The screen only"]
    chat["A chat program"]

    shared <--> commands
    report --> reports
    plan --> plans
    plan <--> week
    week -- "what you worked on" --> progress
    progress --> progresses
    game --> screen
    coach <--> chat
```

## architecture-modules

```mermaid
flowchart TB
    subgraph command["Command"]
        direction LR
        cli["cli"] ~~~ coach["coach"]
    end
    subgraph write["Write: findings to Markdown"]
        direction LR
        report["report"] ~~~ plan["plan"] ~~~ progress["progress"] ~~~ game["game"] ~~~ sheet["sheet"] ~~~ wording["wording"] ~~~ markdown["markdown"]
    end
    subgraph find["Find: what repeats across games"]
        direction LR
        patterns["patterns"] ~~~ learning["learning"] ~~~ themes["themes"] ~~~ lines["lines"] ~~~ paths["paths"]
        style_["style"] ~~~ focus["focus"] ~~~ week["week"] ~~~ compare["compare"]
    end
    subgraph factsgroup["Facts: what happened on each move"]
        direction LR
        facts["facts"] ~~~ tactics["tactics"] ~~~ openings["openings"] ~~~ scoring["scoring"]
    end
    subgraph collect["Collect: games and evaluations"]
        direction LR
        chesscom["chesscom"] ~~~ lichess["lichess"] ~~~ analysis["analysis"] ~~~ stockfish["stockfish"] ~~~ store["store"] ~~~ config["config"]
    end

    command --> write
    write --> find
    find --> factsgroup
    factsgroup --> collect
    command --> collect
```

## architecture-report-run

```mermaid
sequenceDiagram
    actor You
    participant cli
    participant site as Chess.com<br/>or Lichess
    participant db as gambit.db
    participant engine as Stockfish<br/>(4 at once)
    participant writer as facts, findings<br/>and report

    You->>cli: gambit report
    cli->>db: which games are stored?
    cli->>site: ask for the missing ones
    site-->>cli: games
    cli->>db: store the games
    cli->>engine: games without evaluations, newest first
    loop each game that is done
        engine-->>cli: evaluations
        cli->>db: store them, so that Ctrl-C loses little
    end
    opt long run, after 40 games
        cli->>writer: the games so far
        writer-->>You: a first look
    end
    cli->>db: read all evaluations
    cli->>writer: games and evaluations
    writer-->>You: the report, printed and saved
```

## architecture-analysis

```mermaid
flowchart TB
    start["One game"] --> length{"At least 10 half-moves?"}
    length -- "no" --> skip["Leave it out"]
    length -- "yes" --> quick["<b>Quick look</b> at every position<br/>depth 12, two best moves"]
    quick --> costly{"Did a move lose<br/>5 or more points of win chance?"}
    costly -- "no" --> save[("Store")]
    costly -- "yes" --> deep["<b>Deeper look</b> before and after that move<br/>depth 16"]
    deep --> save
    save --> mistake{"Did it lose 10 or more?"}
    mistake -- "no" --> fact["A fact about the move"]
    mistake -- "yes" --> cause["<b>Find the cause</b><br/>forced mate, then material and tactics,<br/>then pawn breaks, or say that none was found"]
    cause --> fact
```

## architecture-database

```mermaid
erDiagram
    games ||--o{ evals : "id = game_id"
    games {
        text username PK
        text id PK "link to the game"
        text site "chess.com or lichess"
        integer end_time
        text time_class
        text data "the Game as JSON"
    }
    evals {
        text game_id PK
        integer ply PK "half-moves played"
        text settings "engine and depths"
        integer depth
        integer cp "score for the side to move"
        text best
        text line "best play"
        integer mate
        integer second "second-best score"
    }
    final_months {
        text username PK
        integer year PK
        integer month PK
    }
    lichess_spans {
        text username PK
        integer start
        integer next "where to go on"
        text open "games still being played"
    }
```
