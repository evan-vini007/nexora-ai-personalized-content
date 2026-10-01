---
title: Basic Data Structures and Algorithms
source: Nexora curated notes
---

# Basic Data Structures and Algorithms

## Stack

A stack is a linear data structure that follows the Last In, First Out (LIFO) principle: the most recently added element is the first one removed. Its main operations are push (add to the top), pop (remove from the top) and peek (read the top without removing it). With an array or linked-list implementation these operations take constant time, O(1). Stacks are used for function call management (the call stack), undo features, expression evaluation and depth-first search. In Java, ArrayDeque is commonly recommended for stack use instead of the legacy Stack class.

## Queue

A queue is a linear data structure that follows the First In, First Out (FIFO) principle: the earliest added element is the first one removed. Its main operations are enqueue (add at the rear) and dequeue (remove from the front), which take O(1) time in a linked-list or circular-buffer implementation. Queues are used for task scheduling, buffering, print spooling and breadth-first search. In Java, Queue is an interface, with implementations such as LinkedList and ArrayDeque. A priority queue removes elements by priority rather than by insertion order.

## Stack versus queue

The key difference is the removal order: a stack removes the newest element first (LIFO), while a queue removes the oldest element first (FIFO).

## Binary search

Binary search finds a target value in a sorted array by repeatedly comparing the target with the middle element and discarding the half that cannot contain it. It requires the array to be sorted. Its time complexity is O(log n), compared with O(n) for linear search, and an iterative implementation uses O(1) extra space. A common way to compute the middle index without integer overflow is mid = low + (high − low) / 2. If the target is not present, binary search reports that it was not found, for example by returning −1.

## Finding the largest element in an array

The largest element of an unsorted array can be found with a single linear scan: start with the first element as the current maximum and compare it with every other element, updating the maximum when a larger value is found. This takes O(n) time and O(1) extra space. Sorting the array first also works but takes O(n log n) time, so it is slower for this task. An empty array has no largest element and should be handled separately.
