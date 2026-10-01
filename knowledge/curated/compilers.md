---
title: How a Compiler Works
source: Nexora curated notes
---

# How a Compiler Works

## Definition

A compiler is a program that translates source code written in a programming language into another form, usually machine code, assembly or an intermediate representation such as bytecode. An interpreter, by contrast, executes a program more directly without first producing a separate translated program; many real systems combine both approaches.

## Phases of compilation

Lexical analysis (scanning) reads the source text and groups characters into tokens such as keywords, identifiers, literals and operators, discarding whitespace and comments.

Syntax analysis (parsing) checks that the token sequence follows the language's grammar and builds a parse tree or abstract syntax tree (AST). Syntax errors are reported in this phase.

Semantic analysis checks meaning that grammar alone cannot express, such as type checking, whether variables are declared before use and whether method calls match their declarations. It typically uses a symbol table.

Intermediate code generation converts the checked program into an intermediate representation that is easier to analyze and optimize.

Optimization transforms the intermediate code to make the program faster or smaller without changing its behavior, for example by constant folding or removing dead code.

Code generation produces the target code, such as machine instructions for a specific processor, including register allocation.

The front end of a compiler (lexical, syntax and semantic analysis) depends on the source language, and the back end (optimization and code generation) depends on the target machine.

## Java compilation

The Java compiler, javac, translates .java source files into platform-independent bytecode stored in .class files. The Java Virtual Machine (JVM) then executes the bytecode, initially by interpreting it, and uses a just-in-time (JIT) compiler to compile frequently executed code into native machine code at run time.
