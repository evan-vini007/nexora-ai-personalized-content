---
title: Recursion
source: Nexora curated notes
---

# Recursion

## Definition

Recursion is a technique in which a function or method solves a problem by calling itself on a smaller or simpler instance of the same problem. In Java, a recursive method is a method that calls itself, directly or indirectly.

## Base case and recursive case

Every correct recursive method needs a base case: a condition under which the method returns a result without making another recursive call. The recursive case reduces the problem and calls the method again. If the base case is missing or is never reached, the calls continue until the program runs out of stack space.

For example, factorial can be defined recursively: factorial(0) = 1 and factorial(n) = n × factorial(n − 1) for n ≥ 1. A Java implementation should handle 0 and 1 in the base case, for example with the condition n <= 1, otherwise factorial(0) would never terminate.

## Recursion and the call stack

Each recursive call creates a new stack frame on the call stack that stores the method's parameters, local variables and return address. Frames remain on the stack until the corresponding call returns. Deep recursion can therefore exhaust the stack; in Java this throws a StackOverflowError. The maximum depth depends on the thread's stack size and on how large each frame is.

## Recursion versus iteration

Any recursive algorithm can be rewritten iteratively, sometimes with an explicit stack data structure.

Recursion is not always faster than iteration. In Java, a recursive solution is usually somewhat slower and uses more memory than an equivalent loop, because every call adds method-call overhead and a stack frame. The Java Virtual Machine does not perform tail-call optimization, so even tail-recursive methods use one stack frame per call.

An iterative loop typically uses a constant amount of stack memory, while a recursive solution uses stack memory proportional to its recursion depth.

Recursion is often preferred when it makes the code clearer, especially for problems that are naturally recursive, such as traversing trees and graphs, divide-and-conquer algorithms like merge sort and quicksort, and backtracking searches.

## Common pitfalls

A naive recursive Fibonacci implementation recomputes the same values many times and takes exponential time. Memoization (caching results) or an iterative version reduces this to linear time.
