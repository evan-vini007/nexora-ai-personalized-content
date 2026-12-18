---
title: Object-Oriented Programming in Java
source: Nexora curated notes
---

# Object-Oriented Programming in Java

## Classes and objects

Object-oriented programming (OOP) organizes software around objects that combine data (fields) and behavior (methods). A class is a blueprint that defines fields and methods; an object is an instance of a class created at run time, in Java usually with the new keyword. The four commonly taught principles of OOP are encapsulation, inheritance, polymorphism and abstraction.

## Encapsulation

Encapsulation bundles data and the methods that operate on it inside a class and restricts direct access to that data. In Java it is usually implemented by declaring fields private and providing public getter and setter methods, which can validate changes. Encapsulation protects an object's internal state and lets the implementation change without affecting code that uses the class.

## Inheritance

Inheritance lets a class acquire the fields and methods of another class. In Java a subclass uses the extends keyword to inherit from a superclass, and the relationship models an "is-a" relationship, for example a Car is a Vehicle. Java supports single inheritance for classes: a class can extend only one class. A class can implement multiple interfaces. Every class implicitly inherits from java.lang.Object. Inheritance supports code reuse, but deep inheritance hierarchies can make code harder to maintain, and composition is often recommended as an alternative.

Private members of a superclass are not directly accessible in the subclass. Constructors are not inherited, although a subclass constructor can call a superclass constructor with super().

## Polymorphism

Polymorphism means "many forms": the same interface or method call can behave differently depending on the object. Java has two main kinds.

Compile-time (static) polymorphism is achieved with method overloading: several methods in the same class share a name but have different parameter lists, and the compiler chooses which one to call.

Run-time (dynamic) polymorphism is achieved with method overriding: a subclass provides its own implementation of a method declared in a superclass or interface. When a method is called through a superclass reference, for example Animal a = new Dog(), the Java Virtual Machine calls the overriding method of the actual object (dynamic method dispatch). The @Override annotation asks the compiler to check that a method really overrides one.

## Abstraction

Abstraction hides implementation details and exposes only essential behavior. Java supports abstraction through abstract classes and interfaces. An abstract class cannot be instantiated and may contain both abstract methods (without a body) and concrete methods. An interface defines a contract that implementing classes must fulfil; since Java 8, interfaces can also contain default and static methods.
